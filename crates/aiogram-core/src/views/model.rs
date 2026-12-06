//! The shared value surface of every view (B-06): the per-type vtable [`Model`] (13 B3, data,
//! not methods), the `TelegramObject` base class that holds `to_json` / `to_dict` /
//! `from_json` / `from_dict` / `replace` / `==` / `hash` / `repr` / pickle once, and seeding
//! (D53).
//!
//! - A view class finds its `Model` through the `_aiogram_model` class attribute (a capsule
//!   naming a `static`), so the base is zero-size and the lookup is O(1) in the type count.
//! - Constructed and replaced objects are documents of canonical bytes ([`super::encode`]); wire
//!   objects keep their received bytes and are made canonical on demand ([`super::canon`]).

use std::borrow::Cow;
use std::ffi::CStr;
use std::ptr::NonNull;
use std::sync::Arc;
use std::sync::atomic::{AtomicPtr, Ordering, fence};

use jiter::{PythonParse, StringCacheMode};
use pyo3::exceptions::{
    PyAttributeError, PyNotImplementedError, PyRuntimeError, PyTypeError, PyValueError,
};
use pyo3::impl_::pyclass::PyClassBaseType;
use pyo3::prelude::*;
use pyo3::pyclass::CompareOp;
use pyo3::types::{
    PyBytes, PyCapsule, PyCapsuleMethods, PyDict, PyList, PyString, PyTuple, PyType,
};
use pyo3::{IntoPyObjectExt, PyClass, ffi, intern};

use super::cache::{PySlot, View, Viewed};
use super::canon;
use super::encode::{self, Built};
use super::node::{Doc, Node, Root};
use crate::decode::{Decode, DecodeError, DecodeResult, Kind, Table};

/// The vtable of one view class: its decode table plus what the table lacks.
pub(crate) struct Model {
    pub(crate) name: &'static str,
    pub(crate) table: &'static Table,
    /// the child type of every `Object` / `Array` field, by field id
    pub(crate) kids: &'static [(u16, Kid)],
    /// fields with one fixed value (a union member's tag, `InaccessibleMessage.date`), as
    /// canonical JSON: always written, and a constructor argument must equal it
    pub(crate) consts: &'static [(u16, &'static str)],
    /// fields with a bot default (`Default(name)`), with its `DefaultBotProperties` name: an
    /// explicit `None` there is a `null` member, part of the value (3.x: it cancels the default)
    pub(crate) bot_defaults: &'static [(u16, &'static str)],
    pub(crate) decode: fn(&[u8]) -> DecodeResult<Root>,
    pub(crate) wrap: Wrap,
    /// a new view of the same object with another bot (B-07, D103)
    pub(crate) rebind: Rebind,
    pub(crate) view: for<'a, 'py> fn(&'a Bound<'py, PyAny>) -> Option<&'a dyn AnyView>,
    /// the view class itself
    pub(crate) class: for<'py> fn(Python<'py>) -> Bound<'py, PyType>,
    /// the registered subclass (B-08, `_core.registry`); null: the class itself
    pub(crate) sub: AtomicPtr<ffi::PyTypeObject>,
}

/// Builds the root view of a document, with a bot, as class `ty` (`None`: the registered one).
pub(crate) type Wrap = for<'py> fn(
    Python<'py>,
    Arc<Doc>,
    Option<Bound<'py, PyAny>>,
    Option<&Bound<'py, PyType>>,
) -> PyResult<Bound<'py, PyAny>>;

/// Builds a new view of `obj`'s data with a bot: same class, same node, an empty cache.
pub(crate) type Rebind =
    for<'py> fn(&Bound<'py, PyAny>, Option<Bound<'py, PyAny>>) -> PyResult<Bound<'py, PyAny>>;

/// What an `Object` / `Array` field holds.
pub(crate) enum Kid {
    Obj(&'static Model),
    Union(&'static UnionModel),
    List(&'static Kid),
}

/// A decoded union, as data: the key whose raw value selects the member (B-14).
pub(crate) struct UnionModel {
    pub(crate) name: &'static str,
    pub(crate) key: &'static str,
    /// raw selector value (quotes included) -> member
    pub(crate) arms: &'static [(&'static [u8], &'static Model)],
    /// the member for any other value, absent included; `None`: an `Unknown…` member
    pub(crate) other: Option<&'static Model>,
}

impl UnionModel {
    pub(crate) fn pick(&self, value: Option<&[u8]>) -> Option<&'static Model> {
        value
            .and_then(|raw| self.arms.iter().find(|(tag, _)| *tag == raw))
            .map(|(_, model)| *model)
            .or(self.other)
    }

    pub(crate) fn has(&self, model: &Model) -> bool {
        self.arms.iter().any(|(_, m)| std::ptr::eq(*m, model))
            || self.other.is_some_and(|m| std::ptr::eq(m, model))
    }
}

impl Model {
    /// A `Model` literal's `sub` field: nothing registered.
    pub(crate) const fn unregistered() -> AtomicPtr<ffi::PyTypeObject> {
        AtomicPtr::new(std::ptr::null_mut())
    }

    pub(crate) fn kid(&self, id: u16) -> Option<&'static Kid> {
        self.kids.iter().find(|(k, _)| *k == id).map(|(_, kid)| kid)
    }

    pub(crate) fn constant(&self, id: u16) -> Option<&'static str> {
        self.consts.iter().find(|(k, _)| *k == id).map(|(_, v)| *v)
    }

    /// The `DefaultBotProperties` name of field `id`, when it has a bot default.
    pub(crate) fn bot_default(&self, id: u16) -> Option<&'static str> {
        self.bot_defaults
            .iter()
            .find(|(k, _)| *k == id)
            .map(|(_, v)| *v)
    }

    pub(crate) fn kind(&self, id: u16) -> Option<Kind> {
        self.table.fields.get(usize::from(id)).map(|f| f.kind)
    }

    /// The Python name of field `id`: its alias when it has one (`from_user`), else the wire name.
    pub(crate) fn py_name(&self, id: u16) -> &'static str {
        let wire = self.table.wire(id);
        self.table
            .keys
            .iter()
            .find(|(name, k)| *k == id && *name != wire)
            .map_or(wire, |(name, _)| *name)
    }
}

/// A view, type-erased, as the base class sees it.
pub(crate) trait AnyView: Send + Sync {
    fn doc(&self) -> &Arc<Doc>;
    /// the object's own bytes inside the document
    fn bytes(&self) -> &[u8];
    fn bot<'py>(&self, py: Python<'py>) -> Option<Bound<'py, PyAny>>;
    fn slot(&self, id: u16) -> Option<&PySlot>;
    /// a failed `Update` (10 Layer 2): no data, only the received bytes
    fn failed(&self) -> bool {
        false
    }
}

impl<T: Viewed> AnyView for View<T> {
    fn doc(&self) -> &Arc<Doc> {
        self.node.doc()
    }
    fn bytes(&self) -> &[u8] {
        self.raw_bytes()
    }
    fn bot<'py>(&self, py: Python<'py>) -> Option<Bound<'py, PyAny>> {
        View::bot(self, py)
    }
    fn slot(&self, id: u16) -> Option<&PySlot> {
        View::slot(self, id)
    }
}

const CAPSULE: &CStr = c"aiogram._core.views.Model";

/// `_aiogram_model` of a view class: a capsule pointing at its `static` model.
pub(crate) fn capsule<'py>(
    py: Python<'py>,
    model: &'static Model,
) -> PyResult<Bound<'py, PyCapsule>> {
    // SAFETY: `model` is a `static`, valid for the whole process; the capsule has no destructor.
    unsafe { PyCapsule::new_with_pointer(py, NonNull::from(model).cast(), CAPSULE) }
}

/// The model of a view class (or of a class derived from one).
pub(crate) fn model_of_type(tp: &Bound<'_, PyAny>) -> Option<&'static Model> {
    let attr = tp.getattr(intern!(tp.py(), "_aiogram_model")).ok()?;
    let capsule = attr.cast::<PyCapsule>().ok()?;
    let ptr = capsule.pointer_checked(Some(CAPSULE)).ok()?;
    // SAFETY: only `capsule` creates capsules with this name (pure Python cannot make one), and it
    // points at a `static Model`. A wrong model on a hand-made subclass is caught by `view`, a
    // checked downcast.
    Some(unsafe { ptr.cast::<Model>().as_ref() })
}

/// The model and the erased view of a view object.
pub(crate) fn state<'a>(obj: &'a Bound<'_, PyAny>) -> Option<(&'static Model, &'a dyn AnyView)> {
    let model = model_of_type(obj.get_type().as_any())?;
    Some((model, (model.view)(obj)?))
}

fn state_or_err<'a>(obj: &'a Bound<'_, PyAny>) -> PyResult<(&'static Model, &'a dyn AnyView)> {
    state(obj)
        .ok_or_else(|| PyTypeError::new_err("TelegramObject is abstract: use a concrete type"))
}

/// Per-class shared code of the `view!` classes (08 §7 item 13: `Self` is the class).
pub(crate) trait ViewClass:
    PyClass<BaseType: Parent, Frozen = pyo3::pyclass::boolean_struct::True> + Sync + Sized
{
    type Data: Viewed + Decode + Send;
    fn make(view: View<Self::Data>) -> Self;
    fn view(&self) -> &View<Self::Data>;
    fn model() -> &'static Model;

    fn decode_root(data: &[u8]) -> DecodeResult<Root> {
        Self::Data::from_slice(data, 0).map(|value| Root::Value(Box::new(value)))
    }

    fn root_view(doc: Arc<Doc>, bot: Option<Bound<'_, PyAny>>) -> PyResult<View<Self::Data>> {
        let node = Node::root(doc, Root::get::<Self::Data>)
            .ok_or_else(|| PyRuntimeError::new_err("document root of another type"))?;
        Ok(View::new(node, bot))
    }

    fn wrap_root<'py>(
        py: Python<'py>,
        doc: Arc<Doc>,
        bot: Option<Bound<'py, PyAny>>,
        ty: Option<&Bound<'py, PyType>>,
    ) -> PyResult<Bound<'py, PyAny>> {
        let view = Self::root_view(doc, bot)?;
        instantiate(py, init(Self::make(view)), Self::model(), ty)
    }

    fn rebind<'py>(
        obj: &Bound<'py, PyAny>,
        bot: Option<Bound<'py, PyAny>>,
    ) -> PyResult<Bound<'py, PyAny>> {
        let node = obj.cast::<Self>()?.get().view().node.clone();
        // the receiver's class, a subclass included (B-08)
        instantiate(
            obj.py(),
            init(Self::make(View::new(node, bot))),
            Self::model(),
            Some(&obj.get_type()),
        )
    }

    fn erased<'a>(obj: &'a Bound<'_, PyAny>) -> Option<&'a dyn AnyView> {
        let obj = obj.cast::<Self>().ok()?;
        Some(obj.get().view() as &dyn AnyView)
    }

    /// `Type(**kwargs)` (D100: keyword-only), unbound.
    fn construct(
        py: Python<'_>,
        model: &'static Model,
        kwargs: Option<&Bound<'_, PyDict>>,
    ) -> PyResult<PyClassInitializer<Self>> {
        let Built { doc, seeds } = encode::build(py, model, None, kwargs, true)?;
        let view = Self::root_view(Arc::clone(&doc), None)?;
        seed(py, model, &view, &doc, None, seeds)?;
        Ok(init(Self::make(view)))
    }
}

/// A pyclass a view class extends: `TelegramObject` or a Bot API base (`MessageOrigin`, ...).
pub(crate) trait Parent:
    PyClass + PyClassBaseType<Initializer = PyClassInitializer<Self>>
{
    /// the initializer of this class and its own bases
    fn initializer() -> PyClassInitializer<Self>;
}

impl Parent for TelegramObject {
    fn initializer() -> PyClassInitializer<Self> {
        PyClassInitializer::from(Self)
    }
}

/// The initializer of a view class under its bases.
pub(crate) fn init<C: PyClass<BaseType: Parent>>(value: C) -> PyClassInitializer<C> {
    C::BaseType::initializer().add_subclass(value)
}

/// A new object of class `C` (`model`'s view class) from `init`, as Python class `ty`, or, for
/// `None`, as the class registered for `model` (`_core.registry`).
///
/// The only place that creates an object of a Python subclass. It allocates through the subtype
/// as pyo3's own `#[new]` does, so the subclass's `__new__` / `__init__` never run and its
/// `__dict__` starts empty. A class that is not `C` or a subclass of it is a `TypeError`, checked
/// here and not by the callers: `ty` may come from pickle data or a crafted `_aiogram_model`.
pub(crate) fn instantiate<'py, C: PyClass>(
    py: Python<'py>,
    init: PyClassInitializer<C>,
    model: &Model,
    ty: Option<&Bound<'py, PyType>>,
) -> PyResult<Bound<'py, PyAny>> {
    let target = match ty {
        Some(ty) => ty.as_type_ptr(),
        None => {
            // the default path: one relaxed load; the fence pairs with `register`'s release store
            let sub = model.sub.load(Ordering::Relaxed);
            if sub.is_null() {
                return Ok(Bound::new(py, init)?.into_any());
            }
            fence(Ordering::Acquire);
            sub
        }
    };
    let own = C::type_object_raw(py);
    if target == own {
        return Ok(Bound::new(py, init)?.into_any());
    }
    // SAFETY: both are live type objects (`ty` is borrowed, a registered class is never freed).
    if unsafe { ffi::PyType_IsSubtype(target, own) } == 0 {
        // SAFETY: as above
        let name = unsafe { Bound::from_borrowed_ptr(py, target.cast()) }
            .cast_into::<PyType>()?
            .qualname()?;
        return Err(PyTypeError::new_err(format!(
            "{name} is not a subclass of {}",
            model.name
        )));
    }
    // SAFETY: `target` is `C`'s type or a subclass of it (checked above), the contract of
    // `tp_new_impl`, which is what pyo3's `#[new]` runs for `Subclass(...)`.
    unsafe {
        pyo3::impl_::pymethods::tp_new_impl::<PyClassInitializer<C>, C>(py, init, target)
            .map(|obj| Bound::from_owned_ptr(py, obj))
    }
}

/// D53: publishes the instances passed for field `id` into the new view's slot, when their bot
/// is the new object's (both unbound, or the same object; plan answer 5). A list field gets a
/// tuple of the passed instances, with fresh views for the other elements.
pub(crate) fn seed<'py>(
    py: Python<'py>,
    model: &'static Model,
    view: &dyn AnyView,
    doc: &Arc<Doc>,
    bot: Option<&Bound<'py, PyAny>>,
    seeds: Vec<(u16, Bound<'py, PyAny>)>,
) -> PyResult<()> {
    let mut fresh: Option<Bound<'py, PyAny>> = None;
    for (id, passed) in seeds {
        let Some(slot) = view.slot(id) else { continue };
        if passed.is_instance_of::<TelegramObject>() {
            if seedable(&passed, bot) {
                slot.publish(passed);
            }
            continue;
        }
        let temp = match &fresh {
            Some(temp) => temp.clone(),
            None => {
                let class = (model.class)(py);
                let temp = (model.wrap)(py, Arc::clone(doc), bot.cloned(), Some(&class))?;
                fresh = Some(temp.clone());
                temp
            }
        };
        let built = temp.getattr(model.py_name(id))?;
        slot.publish(mix(&passed, built, bot)?);
    }
    Ok(())
}

fn seedable(obj: &Bound<'_, PyAny>, bot: Option<&Bound<'_, PyAny>>) -> bool {
    let Some((_, view)) = state(obj) else {
        return false;
    };
    match (view.bot(obj.py()), bot) {
        (None, None) => true,
        (Some(own), Some(bot)) => own.is(bot),
        _ => false,
    }
}

/// `built` (fresh views of the new document) with every seedable passed instance in its place.
fn mix<'py>(
    passed: &Bound<'py, PyAny>,
    built: Bound<'py, PyAny>,
    bot: Option<&Bound<'py, PyAny>>,
) -> PyResult<Bound<'py, PyAny>> {
    if passed.is_instance_of::<TelegramObject>() {
        return Ok(if seedable(passed, bot) {
            passed.clone()
        } else {
            built
        });
    }
    let (Ok(fresh), true) = (
        built.cast::<PyTuple>(),
        passed.is_instance_of::<PyList>() || passed.is_instance_of::<PyTuple>(),
    ) else {
        return Ok(built);
    };
    if passed.len()? != fresh.len() {
        return Ok(built);
    }
    let items = passed
        .try_iter()?
        .zip(fresh.iter())
        .map(|(p, f)| mix(&p?, f, bot))
        .collect::<PyResult<Vec<_>>>()?;
    Ok(PyTuple::new(passed.py(), items)?.into_any())
}

pub(crate) fn value_error(e: impl std::fmt::Display) -> PyErr {
    PyValueError::new_err(e.to_string())
}

fn decode_error(model: &Model, e: &DecodeError) -> PyErr {
    PyValueError::new_err(format!("{}: {e}", model.name))
}

/// The canonical bytes of a view (D93): a canonical document's own slice, else the walk.
pub(crate) fn canonical<'a>(model: &Model, view: &'a dyn AnyView) -> PyResult<Cow<'a, [u8]>> {
    if view.failed() {
        return Err(PyValueError::new_err(
            "this update did not decode: see `decode_error`",
        ));
    }
    if view.doc().canonical {
        return Ok(Cow::Borrowed(view.bytes()));
    }
    canon::canonical(model, view.bytes())
        .map(|(bytes, _)| Cow::Owned(bytes))
        .map_err(value_error)
}

/// A new document from `data` decoded as `model` (wire semantics: the bytes are kept as is).
pub(crate) fn from_bytes<'py>(
    py: Python<'py>,
    model: &'static Model,
    data: &[u8],
    canonical: bool,
    bot: Option<Bound<'py, PyAny>>,
    ty: &Bound<'py, PyType>,
) -> PyResult<Bound<'py, PyAny>> {
    let root = (model.decode)(data).map_err(|e| decode_error(model, &e))?;
    // a fixed value (a tag, `InaccessibleMessage.date`) is checked as a constructor checks it
    for (id, value) in model.consts {
        let wire = model.table.wire(*id);
        if let Some(got) = canon::selector(data, wire)
            && got != value.as_bytes()
        {
            return Err(PyValueError::new_err(format!(
                "{}.{wire} must be {value}",
                model.name
            )));
        }
    }
    let doc = Arc::new(Doc {
        raw: Arc::from(data),
        root,
        canonical,
    });
    (model.wrap)(py, doc, bot, Some(ty))
}

/// Decodes canonical bytes into a document (constructor, `from_dict`, `replace`).
pub(crate) fn canonical_doc(model: &Model, data: Vec<u8>) -> PyResult<Arc<Doc>> {
    let root = (model.decode)(&data).map_err(|e| decode_error(model, &e))?;
    Ok(Arc::new(Doc {
        raw: Arc::from(data),
        root,
        canonical: true,
    }))
}

fn model_of_cls(cls: &Bound<'_, PyType>) -> PyResult<&'static Model> {
    match model_of_type(cls.as_any()) {
        Some(model) => Ok(model),
        None => Err(PyTypeError::new_err(format!(
            "{} is abstract: use a concrete type",
            cls.qualname()?
        ))),
    }
}

/// The base of every type view (zero-size; D83 / B-08 add the Bot API bases below it).
#[pyclass(subclass, frozen, module = "aiogram.types", name = "TelegramObject")]
pub(crate) struct TelegramObject;

#[pymethods]
impl TelegramObject {
    /// Wire JSON (D93): wire names, unix ints, canonical key order, no `null` but the explicit
    /// one of a field with a bot default.
    fn to_json<'py>(slf: &Bound<'py, Self>) -> PyResult<Bound<'py, PyBytes>> {
        let (model, view) = state_or_err(slf.as_any())?;
        Ok(PyBytes::new(slf.py(), &canonical(model, view)?))
    }

    /// The wire shape as builtins (D93): a fresh `dict`, keys interned (13 B2).
    fn to_dict<'py>(slf: &Bound<'py, Self>) -> PyResult<Bound<'py, PyAny>> {
        let (model, view) = state_or_err(slf.as_any())?;
        let bytes = canonical(model, view)?;
        PythonParse {
            cache_mode: StringCacheMode::Keys,
            ..PythonParse::default()
        }
        .python_parse(slf.py(), &bytes)
        .map_err(|e| PyValueError::new_err(e.description(&bytes)))
    }

    /// Decodes wire JSON (`bytes` or `str`); the object keeps these bytes (`raw_json`, D108).
    #[classmethod]
    #[pyo3(signature = (data, *, bot = None))]
    fn from_json<'py>(
        cls: &Bound<'py, PyType>,
        data: &Bound<'py, PyAny>,
        bot: Option<Bound<'py, PyAny>>,
    ) -> PyResult<Bound<'py, PyAny>> {
        let model = model_of_cls(cls)?;
        let bytes: Cow<'_, [u8]> = if let Ok(b) = data.cast::<PyBytes>() {
            Cow::Borrowed(b.as_bytes())
        } else if let Ok(s) = data.cast::<PyString>() {
            Cow::Owned(s.to_str()?.as_bytes().to_vec())
        } else {
            return Err(PyTypeError::new_err(format!(
                "{}.from_json() takes bytes or str, not {}",
                model.name,
                data.get_type().name()?
            )));
        };
        from_bytes(cls.py(), model, &bytes, false, bot, cls)
    }

    /// Validates a wire-shaped `dict` (`from` or `from_user`); Python values are accepted too.
    #[classmethod]
    #[pyo3(signature = (data, *, bot = None))]
    fn from_dict<'py>(
        cls: &Bound<'py, PyType>,
        data: &Bound<'py, PyAny>,
        bot: Option<Bound<'py, PyAny>>,
    ) -> PyResult<Bound<'py, PyAny>> {
        let py = cls.py();
        let model = model_of_cls(cls)?;
        let dict = data.cast::<PyDict>().map_err(|_| {
            PyTypeError::new_err(format!("{}.from_dict() takes a dict", model.name))
        })?;
        let Built { doc, seeds } = encode::build(py, model, None, Some(dict), false)?;
        let obj = (model.wrap)(py, Arc::clone(&doc), bot.clone(), Some(cls))?;
        if let Some(view) = (model.view)(&obj) {
            seed(py, model, view, &doc, bot.as_ref(), seeds)?;
        }
        Ok(obj)
    }

    /// A copy with `changes` applied (`None` unsets a field, `Default(...)` too; on a field with
    /// a bot default `None` is an explicit `null` instead): validated, canonical bytes (D108),
    /// the same bot.
    #[pyo3(signature = (**changes))]
    fn replace<'py>(
        slf: &Bound<'py, Self>,
        changes: Option<&Bound<'py, PyDict>>,
    ) -> PyResult<Bound<'py, PyAny>> {
        let py = slf.py();
        let (model, view) = state_or_err(slf.as_any())?;
        let base = canonical(model, view)?;
        let bot = view.bot(py);
        let Built { doc, seeds } = encode::build(py, model, Some(&base), changes, true)?;
        let obj = (model.wrap)(py, Arc::clone(&doc), bot.clone(), Some(&slf.get_type()))?;
        if let Some(new) = (model.view)(&obj) {
            seed(py, model, new, &doc, bot.as_ref(), seeds)?;
        }
        Ok(obj)
    }

    /// The bot this view is bound to, else `None`; its children carry the same one (D103).
    #[getter]
    fn bot<'py>(slf: &Bound<'py, Self>) -> PyResult<Option<Bound<'py, PyAny>>> {
        Ok(state_or_err(slf.as_any())?.1.bot(slf.py()))
    }

    /// A view of the same data bound to `bot` (`None`: unbound), with its own cache (D103):
    /// O(1), and neither view redirects the other. The object itself when `bot` is its bot.
    fn as_<'py>(
        slf: &Bound<'py, Self>,
        bot: Option<Bound<'py, PyAny>>,
    ) -> PyResult<Bound<'py, PyAny>> {
        let (model, view) = state_or_err(slf.as_any())?;
        let same = match (view.bot(slf.py()), &bot) {
            (None, None) => true,
            (Some(own), Some(bot)) => own.is(bot),
            _ => false,
        };
        if same {
            return Ok(slf.clone().into_any());
        }
        (model.rebind)(slf.as_any(), bot)
    }

    /// Values are immutable: a copy is the object itself, bot included (`__reduce__` would
    /// drop the bot, as pickle does). A subclass instance with state (`__getstate__()`) gets a
    /// new object of its class with the same data and bot, and a copy of the state.
    fn __copy__<'py>(slf: &Bound<'py, Self>) -> PyResult<Bound<'py, PyAny>> {
        copy_with(slf.as_any(), None)
    }

    fn __deepcopy__<'py>(
        slf: &Bound<'py, Self>,
        memo: &Bound<'py, PyAny>,
    ) -> PyResult<Bound<'py, PyAny>> {
        copy_with(slf.as_any(), Some(memo))
    }

    /// `copy.replace(obj, **changes)` (3.13+): [`replace`](Self::replace).
    #[pyo3(signature = (**changes))]
    fn __replace__<'py>(
        slf: &Bound<'py, Self>,
        changes: Option<&Bound<'py, PyDict>>,
    ) -> PyResult<Bound<'py, PyAny>> {
        Self::replace(slf, changes)
    }

    /// Same class and equal data; the bot binding is ignored (D84, D108).
    fn __richcmp__<'py>(
        slf: &Bound<'py, Self>,
        other: &Bound<'py, PyAny>,
        op: CompareOp,
    ) -> PyResult<Bound<'py, PyAny>> {
        let py = slf.py();
        let equal = match op {
            CompareOp::Eq | CompareOp::Ne if slf.get_type().is(other.get_type()) => {
                equal(slf.as_any(), other)?
            }
            _ => return Ok(py.NotImplemented().into_bound(py)),
        };
        (equal == matches!(op, CompareOp::Eq)).into_bound_py_any(py)
    }

    /// Hashable only when every field is (D108): an extra holding a list or an object is not.
    fn __hash__(slf: &Bound<'_, Self>) -> PyResult<isize> {
        let (model, view) = state_or_err(slf.as_any())?;
        let bytes = if view.failed() {
            view.bytes().to_vec()
        } else {
            let (bytes, unhashable) = canon::canonical(model, view.bytes()).map_err(value_error)?;
            if let Some(field) = unhashable {
                return Err(PyTypeError::new_err(format!(
                    "unhashable {}: field {field} holds a list or an object",
                    model.name
                )));
            }
            bytes
        };
        // Python's `bytes` hash: keyed per process (PEP 456), so crafted input cannot collide
        PyBytes::new(slf.py(), &bytes).hash()
    }

    /// `Type(field=value, …)`: Python names, set fields in table order, then extras.
    fn __repr__(slf: &Bound<'_, Self>) -> PyResult<String> {
        let (model, view) = state_or_err(slf.as_any())?;
        if view.failed() {
            return Ok(format!("{}(<failed>)", slf.get_type().qualname()?));
        }
        let bytes = canonical(model, view)?;
        let mut parts = Vec::new();
        for member in canon::members(model, &bytes).map_err(value_error)? {
            let raw = || super::convert::parse(slf.py(), &bytes[member.value.clone()]);
            let value = match member.id {
                // an `Unknown…` union member has no class yet (C-19): its JSON, as for opaque fields
                Some(id) if model.kind(id) != Some(Kind::Opaque) => {
                    match slf.getattr(model.py_name(id)) {
                        Err(e) if e.is_instance_of::<PyNotImplementedError>(slf.py()) => raw()?,
                        other => other?,
                    }
                }
                _ => raw()?,
            };
            let name = member
                .id
                .map_or(member.key.as_str(), |id| model.py_name(id));
            parts.push(format!("{name}={}", value.repr()?));
        }
        Ok(format!(
            "{}({})",
            slf.get_type().qualname()?,
            parts.join(", ")
        ))
    }

    /// Pickle (D108): the object's `raw_json` (exact or canonical bytes), never its bot (plan
    /// answer 7). The classes claim `aiogram.types` without being there yet (PD-03), so the
    /// loader is a `_core` function rather than `type(obj)._from_json` (plan answer 6).
    ///
    /// A subclass instance (B-08) adds its class and its `__getstate__()`, which pickle restores
    /// (a `__setstate__` of the subclass included).
    fn __reduce__<'py>(slf: &Bound<'py, Self>) -> PyResult<Bound<'py, PyTuple>> {
        let py = slf.py();
        let (model, view) = state_or_err(slf.as_any())?;
        if view.failed() {
            return Err(PyValueError::new_err(
                "cannot pickle an update that did not decode",
            ));
        }
        let load = py.import("aiogram._core.views")?.getattr("_load")?;
        let data = PyBytes::new(py, view.bytes());
        let cls = slf.get_type();
        if cls.is((model.class)(py)) {
            return PyTuple::new(py, [load, (model.name, data).into_bound_py_any(py)?]);
        }
        let args = (model.name, data, &cls).into_bound_py_any(py)?;
        let state = slf.call_method0(intern!(py, "__getstate__"))?;
        if state.is_none() {
            return PyTuple::new(py, [load, args]);
        }
        PyTuple::new(py, [load, args, state])
    }
}

fn equal(a: &Bound<'_, PyAny>, b: &Bound<'_, PyAny>) -> PyResult<bool> {
    let ((model, left), (_, right)) = (state_or_err(a)?, state_or_err(b)?);
    if left.failed() || right.failed() {
        return Ok(left.failed() == right.failed() && left.bytes() == right.bytes());
    }
    if left.bytes() == right.bytes() {
        return Ok(true);
    }
    // no canonical form (an extra deeper than 128 levels, D87): the raw bytes decided
    Ok(match (canonical(model, left), canonical(model, right)) {
        (Ok(a), Ok(b)) => a == b,
        _ => false,
    })
}

/// A copy of `obj` with its state copied (`memo`: deep). Without state, `obj` itself.
fn copy_with<'py>(
    obj: &Bound<'py, PyAny>,
    memo: Option<&Bound<'py, PyAny>>,
) -> PyResult<Bound<'py, PyAny>> {
    let py = obj.py();
    let (model, view) = state_or_err(obj)?;
    let cls = obj.get_type();
    if cls.is((model.class)(py)) || view.failed() {
        return Ok(obj.clone());
    }
    let state = obj.call_method0(intern!(py, "__getstate__"))?;
    if state.is_none() {
        return Ok(obj.clone());
    }
    let new = from_bytes(
        py,
        model,
        view.bytes(),
        view.doc().canonical,
        view.bot(py),
        &cls,
    )?;
    let copy = py.import("copy")?;
    let deep = |value: Bound<'py, PyAny>| match memo {
        Some(memo) => copy.call_method1(intern!(py, "deepcopy"), (value, memo)),
        None => Ok(value),
    };
    if let Some(memo) = memo {
        // a cycle back to `obj` (in the state or a child) resolves to the copy
        memo.set_item(obj.as_ptr() as usize, &new)?;
    }
    // the children built or passed so far, with their classes and state: the same objects for a
    // copy, deep copies for a deepcopy (the new object has the same bytes, so the same slots)
    if let Some(fresh) = (model.view)(&new) {
        for id in 0..model.table.fields.len() {
            let id = u16::try_from(id).map_err(value_error)?;
            if let (Some(old), Some(slot)) = (view.slot(id).and_then(|s| s.get(py)), fresh.slot(id))
            {
                slot.publish(deep(old)?);
            }
        }
    }
    set_state(&new, deep(state)?)?;
    Ok(new)
}

/// What pickle's BUILD does with a `__getstate__()` value: `__setstate__`, else the `__dict__`
/// part merged and the `__slots__` part set.
fn set_state<'py>(obj: &Bound<'py, PyAny>, state: Bound<'py, PyAny>) -> PyResult<()> {
    let py = obj.py();
    match obj.getattr(intern!(py, "__setstate__")) {
        Ok(setstate) => {
            setstate.call1((state,))?;
            return Ok(());
        }
        Err(e) if !e.is_instance_of::<PyAttributeError>(py) => return Err(e),
        Err(_) => {}
    }
    let (dict, slots) = match state.cast::<PyTuple>() {
        Ok(pair) if pair.len() == 2 => (pair.get_item(0)?, Some(pair.get_item(1)?)),
        _ => (state, None),
    };
    if !dict.is_none() {
        // `copy.copy` semantics: a new dict, the same values
        obj.getattr(intern!(py, "__dict__"))?
            .call_method1(intern!(py, "update"), (dict,))?;
    }
    if let Some(slots) = slots.filter(|s| !s.is_none()) {
        for item in slots.call_method0(intern!(py, "items"))?.try_iter()? {
            let (name, value): (Bound<'py, PyAny>, Bound<'py, PyAny>) = item?.extract()?;
            obj.setattr(name.cast_into::<PyString>()?, value)?;
        }
    }
    Ok(())
}

/// The pickle loader: `name`'s `from_json` (unbound), as class `cls` (B-08: a subclass of
/// `name`'s class; `TypeError` otherwise), else as `name`'s own class.
#[pyfunction]
#[pyo3(signature = (name, data, cls = None))]
pub(crate) fn _load<'py>(
    py: Python<'py>,
    name: &str,
    data: &[u8],
    cls: Option<Bound<'py, PyType>>,
) -> PyResult<Bound<'py, PyAny>> {
    let model = super::types::MODELS
        .iter()
        .find(|m| m.name == name)
        .ok_or_else(|| PyValueError::new_err(format!("unknown type {name}")))?;
    let cls = cls.unwrap_or_else(|| (model.class)(py));
    from_bytes(py, model, data, false, None, &cls)
}
