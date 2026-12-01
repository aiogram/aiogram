//! The per-view cache (R03, R04): one [`PySlot`] per present non-scalar field, published by
//! compare-and-set, never under a lock.

use std::mem::ManuallyDrop;
use std::ptr;
use std::sync::atomic::{AtomicPtr, Ordering};

use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyTuple};
use pyo3::{PyTraverseError, PyVisit, ffi};

use super::convert;
use super::model::{ViewClass, init, instantiate};
use super::node::Node;
use crate::decode::{Kind, Raw, Table, bit};

/// A set-once Python reference: null is empty. A racing loser drops its value and returns the
/// winner's; nothing blocks (R03). Only the garbage collector clears it (`tp_clear` runs on
/// unreachable objects only).
pub(crate) struct PySlot(AtomicPtr<ffi::PyObject>);

impl PySlot {
    pub(crate) fn new(value: Option<Bound<'_, PyAny>>) -> Self {
        Self(AtomicPtr::new(
            value.map_or(ptr::null_mut(), Bound::into_ptr),
        ))
    }

    pub(crate) fn get<'py>(&self, py: Python<'py>) -> Option<Bound<'py, PyAny>> {
        let raw = self.0.load(Ordering::Acquire);
        // SAFETY: a non-null pointer is a reference this slot owns until `clear` / drop.
        (!raw.is_null()).then(|| unsafe { Bound::from_borrowed_ptr(py, raw) })
    }

    /// Publishes `value` unless the slot is set; returns what the slot holds.
    pub(crate) fn publish<'py>(&self, value: Bound<'py, PyAny>) -> Bound<'py, PyAny> {
        let py = value.py();
        let raw = value.clone().into_ptr();
        match self
            .0
            .compare_exchange(ptr::null_mut(), raw, Ordering::AcqRel, Ordering::Acquire)
        {
            Ok(_) => value,
            Err(winner) => {
                // SAFETY: `raw` is the reference taken above, never published.
                drop(unsafe { Bound::from_owned_ptr(py, raw) });
                // SAFETY: `winner` is non-null and owned by the slot.
                unsafe { Bound::from_borrowed_ptr(py, winner) }
            }
        }
    }

    pub(crate) fn traverse(&self, visit: &PyVisit<'_>) -> Result<(), PyTraverseError> {
        let raw = self.0.load(Ordering::Acquire);
        if raw.is_null() {
            return Ok(());
        }
        // SAFETY: tp_traverse runs attached; `ManuallyDrop` keeps the refcount untouched.
        let py = unsafe { Python::assume_attached() };
        let held = ManuallyDrop::new(unsafe { Bound::from_owned_ptr(py, raw) }.unbind());
        visit.call(&*held)
    }

    pub(crate) fn clear(&self) {
        let raw = self.0.swap(ptr::null_mut(), Ordering::AcqRel);
        if !raw.is_null() {
            // SAFETY: the slot owned `raw`, and the swap gave that reference to this thread.
            Python::attach(|py| drop(unsafe { Bound::from_owned_ptr(py, raw) }));
        }
    }
}

impl Drop for PySlot {
    fn drop(&mut self) {
        self.clear();
    }
}

/// Value kinds whose getter builds a Python object worth keeping: strings, datetimes, objects,
/// tuples. Ints, bools and interned enum strings are converted on every access.
const fn cached(kind: Kind) -> bool {
    matches!(
        kind,
        Kind::Str | Kind::UnixTime | Kind::ChatId | Kind::Object | Kind::Array
    )
}

/// The bitset of a table's cached fields, `[u64; ceil(fields / 64)]`.
pub(crate) const fn cached_mask<const N: usize>(table: &Table) -> [u64; N] {
    let mut mask = [0; N];
    let mut id = 0;
    while id < table.fields.len() {
        if cached(table.fields[id].kind) {
            mask[id / 64] |= 1 << (id % 64);
        }
        id += 1;
    }
    mask
}

/// A decoded type with a view.
pub(crate) trait Viewed: Sync + 'static {
    /// [`cached_mask`] of the type's table
    const CACHED: &'static [u64];
    fn span(&self) -> Raw;
    fn present(&self) -> &[u64];
}

/// The state of one view: the data, the view's bot and its cache.
pub(crate) struct View<T> {
    pub(crate) node: Node<T>,
    bot: PySlot,
    /// one slot per set bit of `present & CACHED`, in field order (an empty box allocates nothing)
    cache: Box<[PySlot]>,
}

impl<T: Viewed> View<T> {
    pub(crate) fn new(node: Node<T>, bot: Option<Bound<'_, PyAny>>) -> Self {
        let present = node.get().present();
        let slots = present
            .iter()
            .zip(T::CACHED)
            .map(|(p, c)| (p & c).count_ones() as usize)
            .sum();
        Self {
            node,
            bot: PySlot::new(bot),
            cache: (0..slots).map(|_| PySlot::new(None)).collect(),
        }
    }

    pub(crate) fn data(&self) -> &T {
        self.node.get()
    }

    pub(crate) fn bot<'py>(&self, py: Python<'py>) -> Option<Bound<'py, PyAny>> {
        self.bot.get(py)
    }

    /// The slot of field `id`: its rank among the present cached fields; `None` when the field
    /// is not present (or not a cached kind).
    pub(crate) fn slot(&self, id: u16) -> Option<&PySlot> {
        let present = self.data().present();
        let mask = |word: usize| {
            present.get(word).copied().unwrap_or(0) & T::CACHED.get(word).copied().unwrap_or(0)
        };
        if !bit(present, id) || !bit(T::CACHED, id) {
            return None;
        }
        let word = usize::from(id / 64);
        let below = (0..word).map(|w| mask(w).count_ones()).sum::<u32>()
            + (mask(word) & ((1u64 << (id % 64)) - 1)).count_ones();
        self.cache.get(below as usize)
    }

    /// The cached value of field `id`, else `build()` published (`None`: the field is unset).
    pub(crate) fn cached<'py>(
        &self,
        py: Python<'py>,
        id: u16,
        build: impl FnOnce() -> PyResult<Option<Bound<'py, PyAny>>>,
    ) -> PyResult<Option<Bound<'py, PyAny>>> {
        let slot = self.slot(id);
        if let Some(hit) = slot.and_then(|s| s.get(py)) {
            return Ok(Some(hit));
        }
        Ok(match (build()?, slot) {
            (Some(value), Some(slot)) => Some(slot.publish(value)),
            (value, _) => value,
        })
    }

    pub(crate) fn str<'py>(
        &self,
        py: Python<'py>,
        id: u16,
        f: impl FnOnce(&T) -> Option<&str>,
    ) -> PyResult<Option<Bound<'py, PyAny>>> {
        self.cached(py, id, || {
            Ok(f(self.data()).map(|s| pyo3::types::PyString::new(py, s).into_any()))
        })
    }

    pub(crate) fn time<'py>(
        &self,
        py: Python<'py>,
        id: u16,
        f: impl FnOnce(&T) -> Option<i64>,
    ) -> PyResult<Option<Bound<'py, PyAny>>> {
        self.cached(py, id, || {
            f(self.data()).map(|t| convert::utc(py, t)).transpose()
        })
    }

    /// A child view of class `C`, built from `make`.
    pub(crate) fn obj<'py, U: Viewed, C: ViewClass<Data = U>>(
        &self,
        py: Python<'py>,
        id: u16,
        f: impl for<'a> FnOnce(&'a T) -> Option<&'a U>,
        make: fn(View<U>) -> C,
    ) -> PyResult<Option<Bound<'py, PyAny>>> {
        self.cached(py, id, || {
            self.node
                .child(f)
                .map(|node| self.wrap(py, node, make))
                .transpose()
        })
    }

    /// A tuple of child views of class `C` (D106).
    pub(crate) fn tuple<'py, U: Viewed, C: ViewClass<Data = U>>(
        &self,
        py: Python<'py>,
        id: u16,
        f: impl for<'a> FnOnce(&'a T) -> Option<&'a [U]>,
        make: fn(View<U>) -> C,
    ) -> PyResult<Option<Bound<'py, PyAny>>> {
        self.cached(py, id, || {
            self.node
                .each(f)
                .map(|nodes| self.wrap_all(py, nodes, make))
                .transpose()
        })
    }

    pub(crate) fn wrap<'py, U: Viewed, C: ViewClass<Data = U>>(
        &self,
        py: Python<'py>,
        node: Node<U>,
        make: fn(View<U>) -> C,
    ) -> PyResult<Bound<'py, PyAny>> {
        // the registered class, if any (`_core.registry`)
        instantiate(
            py,
            init(make(View::new(node, self.bot(py)))),
            C::model(),
            None,
        )
    }

    pub(crate) fn wrap_all<'py, U: Viewed, C: ViewClass<Data = U>>(
        &self,
        py: Python<'py>,
        nodes: Vec<Node<U>>,
        make: fn(View<U>) -> C,
    ) -> PyResult<Bound<'py, PyAny>> {
        let items = nodes
            .into_iter()
            .map(|node| self.wrap(py, node, make))
            .collect::<PyResult<Vec<_>>>()?;
        Ok(PyTuple::new(py, items)?.into_any())
    }

    /// `.raw`: a fresh `dict` of the object's received bytes (D108).
    pub(crate) fn raw<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyAny>> {
        convert::parse(py, self.raw_bytes())
    }

    /// `.raw_json`: the object's received bytes (D108).
    pub(crate) fn raw_json<'py>(&self, py: Python<'py>) -> Bound<'py, PyBytes> {
        PyBytes::new(py, self.raw_bytes())
    }

    pub(crate) fn raw_bytes(&self) -> &[u8] {
        self.data()
            .span()
            .slice(&self.node.doc().raw)
            .unwrap_or_default()
    }

    pub(crate) fn traverse(&self, visit: &PyVisit<'_>) -> Result<(), PyTraverseError> {
        self.bot.traverse(visit)?;
        self.cache.iter().try_for_each(|slot| slot.traverse(visit))
    }

    pub(crate) fn clear(&self) {
        self.bot.clear();
        self.cache.iter().for_each(PySlot::clear);
    }
}
