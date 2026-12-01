//! `aiogram._core.registry` (stub: `aiogram/_core/registry.pyi`): the Python subclass the
//! decoder creates for a type (B-08, 01 §3.5). Not wired into `aiogram.types` (PD-03).
//!
//! - One slot per view class (`Model::sub`), so the default path reads only its own class's
//!   slot: one relaxed load (`model::instantiate`).
//! - Free-threading: writers are serialised by [`KEEP`] (a warning runs outside it) and publish
//!   with a release store. A
//!   registered class is kept here for the life of the process, so a reader that loaded its
//!   pointer just before a replacement never sees a freed type.
//! - Objects already built keep their class; a new entry applies to objects built after it.

use std::ptr;
use std::sync::atomic::Ordering;
use std::sync::{Mutex, PoisonError};

use pyo3::exceptions::{PyRuntimeWarning, PyTypeError};
use pyo3::prelude::*;
use pyo3::types::PyType;
use pyo3::{PyTypeInfo, ffi};

use super::model::model_of_type;

/// Every class ever registered, never released (see the module docs).
// ponytail: grows by one per distinct registered class; classes are module-level in practice
static KEEP: Mutex<Vec<Py<PyType>>> = Mutex::new(Vec::new());

/// Makes the decoder create `sub` wherever it creates `base`: children, union members and the
/// `aiogram._core.decode` entry points. `register(base, base)` restores the default.
///
/// `base` must be a concrete type class, `sub` a subclass of it that is not abstract
/// (`TypeError` otherwise). Replacing one registered subclass with another warns
/// (`RuntimeWarning`) before it takes effect.
#[pyfunction]
#[pyo3(name = "register")]
fn register_class(
    py: Python<'_>,
    base: &Bound<'_, PyType>,
    sub: &Bound<'_, PyType>,
) -> PyResult<()> {
    let Some(model) = model_of_type(base.as_any()).filter(|model| (model.class)(py).is(base))
    else {
        return Err(PyTypeError::new_err(format!(
            "{} is not a concrete aiogram type",
            base.qualname()?
        )));
    };
    if !sub.is_subclass(base)? {
        return Err(PyTypeError::new_err(format!(
            "{} is not a subclass of {}",
            sub.qualname()?,
            model.name
        )));
    }
    // a subclass that names another type's model would fail every use of its objects
    if !model_of_type(sub.as_any()).is_some_and(|own| std::ptr::eq(own, model)) {
        return Err(PyTypeError::new_err(format!(
            "{} overrides the model of {}",
            sub.qualname()?,
            model.name
        )));
    }
    // SAFETY: `sub` is a live type object
    if unsafe { ffi::PyType_GetFlags(sub.as_type_ptr()) } & ffi::Py_TPFLAGS_IS_ABSTRACT != 0 {
        return Err(PyTypeError::new_err(format!(
            "{} is abstract: every decoded {} would fail to instantiate",
            sub.qualname()?,
            model.name
        )));
    }
    let new = if sub.is(base) {
        ptr::null_mut()
    } else {
        sub.as_type_ptr()
    };
    // the class a warning was emitted for; another writer may change the slot while it runs
    let mut warned = ptr::null_mut();
    loop {
        // nothing panics while the lock is held, so a poisoned lock still holds a valid list
        let mut keep = KEEP.lock().unwrap_or_else(PoisonError::into_inner);
        let old = model.sub.load(Ordering::Relaxed);
        if !old.is_null() && !new.is_null() && old != new && old != warned {
            // outside the lock (a warning runs Python code) and before the store: a warning
            // turned into an error leaves the registry unchanged
            drop(keep);
            warn_replacing(py, model.name, old, sub)?;
            warned = old;
            continue;
        }
        if !new.is_null() && !keep.iter().any(|kept| kept.as_ptr() == new.cast()) {
            keep.push(sub.clone().unbind());
        }
        model.sub.store(new, Ordering::Release);
        return Ok(());
    }
}

fn warn_replacing(
    py: Python<'_>,
    name: &str,
    old: *mut ffi::PyTypeObject,
    sub: &Bound<'_, PyType>,
) -> PyResult<()> {
    // SAFETY: a registered class is never freed (`KEEP`)
    let old = unsafe { Bound::from_borrowed_ptr(py, old.cast()) }.cast_into::<PyType>()?;
    let msg = format!(
        "replacing the registered {name} subclass {} with {}",
        old.qualname()?,
        sub.qualname()?
    );
    PyErr::warn(
        py,
        &PyRuntimeWarning::type_object(py),
        &std::ffi::CString::new(msg)?,
        1,
    )
}

/// Fills `aiogram._core.registry`.
pub(crate) fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(register_class, m)?)
}
