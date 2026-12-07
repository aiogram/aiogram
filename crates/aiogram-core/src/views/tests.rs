//! Paths the Python suite cannot reach: a lost publication race, the compile-time mask, and
//! the fallbacks for table bugs.

use pyo3::prelude::*;
use pyo3::types::PyString;

use super::cache::{PySlot, cached_mask};
use super::convert::{self, Strings};
use crate::decode::IStr;
use crate::generated::types::{MESSAGE_ENTITY, USER};

#[test]
fn a_losing_publish_returns_the_winner() {
    Python::initialize();
    Python::attach(|py| {
        let slot = PySlot::new(None);
        let first = PyString::new(py, "first").into_any();
        let second = PyString::new(py, "second").into_any();
        assert!(slot.publish(first.clone()).is(&first));
        assert!(slot.publish(second).is(&first));
        assert!(slot.get(py).is_some_and(|v| v.is(&first)));
        slot.clear();
        assert!(slot.get(py).is_none());
    });
}

#[test]
fn racing_publishes_share_one_value_and_free_the_losers() {
    // B-11 (R03): every thread publishes its own object into one slot; all get the winner's,
    // and each loser's object is back to the one reference its thread kept. The publishes contend
    // on a free-threaded libpython (the TSan job links 3.14t); a GIL build serialises them and
    // checks the loser path only.
    Python::initialize();
    for _ in 0..50 {
        race_one_slot();
    }
}

fn race_one_slot() {
    use std::sync::{Arc, Barrier};

    const THREADS: usize = 16;
    let slot = Arc::new(PySlot::new(None));
    let barrier = Arc::new(Barrier::new(THREADS));
    let results: Vec<(Py<PyAny>, usize)> = (0..THREADS)
        .map(|_| {
            let (slot, barrier) = (Arc::clone(&slot), Arc::clone(&barrier));
            std::thread::spawn(move || {
                barrier.wait(); // outside `attach`: a GIL build would deadlock on it
                Python::attach(|py| {
                    let mine = pyo3::types::PyList::empty(py).into_any();
                    let got = slot.publish(mine.clone()).as_ptr() as usize;
                    (mine.unbind(), got)
                })
            })
        })
        .collect::<Vec<_>>()
        .into_iter()
        .map(|handle| handle.join().unwrap())
        .collect();
    // counted after every publish and its temporaries are gone
    Python::attach(|py| {
        let winner = results[0].1;
        assert!(results.iter().all(|(_, got)| *got == winner));
        let mut winners = 0;
        for (mine, _) in &results {
            let won = mine.as_ptr() as usize == winner;
            winners += usize::from(won);
            // SAFETY: `mine` is a live object `results` holds
            let refs = unsafe { pyo3::ffi::Py_REFCNT(mine.bind(py).as_ptr()) };
            // `results` plus the slot's reference for the winner; a leaked loser would show 2
            assert_eq!(refs, if won { 2 } else { 1 });
        }
        assert_eq!(winners, 1);
    });
    slot.clear();
}

#[test]
fn cached_mask_marks_non_scalar_fields() {
    // User: first_name, last_name, username (ids 2..=4); MessageEntity: url, user, language,
    // custom_emoji_id, date_time_format (3, 4, 5, 6, 8)
    assert_eq!(cached_mask::<1>(&USER), [0b1_1100]);
    assert_eq!(cached_mask::<1>(&MESSAGE_ENTITY), [0b1_0111_1000]);
}

static NAMES: Strings = Strings::new();

#[test]
fn table_bugs_still_give_the_right_string() {
    Python::initialize();
    Python::attach(|py| {
        // an index past the names (`NAMES` / `KNOWN` out of step)
        let s = convert::interned(py, &NAMES, &["a", "b"], 5);
        assert_eq!(s.to_str().ok(), Some(""));
        // an `IStr::Known` outside the intern table
        let s = convert::istr(py, &IStr::Known("not-interned"));
        assert_eq!(s.to_str().ok(), Some("not-interned"));
    });
}

mod canon_paths {
    //! B-06: the canonical walk on a table with an `F64` field (no spike type has one).

    use pyo3::exceptions::PyRuntimeError;
    use pyo3::prelude::*;

    use crate::decode::{DecodeResult, Field, Kind, Table};
    use crate::views::canon::canonical;
    use crate::views::model::{AnyView, Model};
    use crate::views::node::{Doc, Root};

    static FLOATS: Table = Table {
        fields: &[Field::new("x", Kind::F64, false, false)],
        keys: &[("x", 0)],
    };

    fn decode(_: &[u8]) -> DecodeResult<Root> {
        Ok(Root::Value(Box::new(())))
    }

    fn wrap<'py>(
        _: Python<'py>,
        _: std::sync::Arc<Doc>,
        _: Option<Bound<'py, PyAny>>,
        _: Option<&Bound<'py, pyo3::types::PyType>>,
    ) -> PyResult<Bound<'py, PyAny>> {
        Err(PyRuntimeError::new_err("test model"))
    }

    fn rebind<'py>(
        _: &Bound<'py, PyAny>,
        _: Option<Bound<'py, PyAny>>,
    ) -> PyResult<Bound<'py, PyAny>> {
        Err(PyRuntimeError::new_err("test model"))
    }

    fn view<'a>(_: &'a Bound<'_, PyAny>) -> Option<&'a dyn AnyView> {
        None
    }

    static MODEL: Model = Model {
        name: "Floats",
        table: &FLOATS,
        kids: &[],
        consts: &[],
        bot_defaults: &[],
        decode,
        wrap,
        rebind,
        view,
        class: <pyo3::types::PyDict as pyo3::PyTypeInfo>::type_object,
        sub: Model::unregistered(),
    };

    fn canon(data: &[u8]) -> String {
        canonical(&MODEL, data)
            .map(|(bytes, _)| String::from_utf8(bytes).unwrap_or_default())
            .unwrap_or_else(|e| e.to_string())
    }

    #[test]
    fn f64_fields_are_written_as_python_floats() {
        assert_eq!(canon(br#"{"x":1}"#), r#"{"x":1.0}"#);
        assert_eq!(canon(br#"{"x":1e2,"y":1e2}"#), r#"{"x":100.0,"y":100.0}"#);
        // not a number: written as is, the decoder judges it
        assert_eq!(canon(br#"{"x":"s"}"#), r#"{"x":"s"}"#);
        assert_eq!(
            canon(b"{"),
            "invalid JSON: EOF while parsing an object at index 1"
        );
        assert!(canon(b"{} x").starts_with("invalid JSON"));
    }

    #[test]
    fn the_test_model_functions_run() {
        Python::initialize();
        Python::attach(|py| {
            assert!((MODEL.decode)(b"{}").is_ok());
            let doc = std::sync::Arc::new(Doc {
                raw: std::sync::Arc::from(&b"{}"[..]),
                root: Root::Value(Box::new(())),
                canonical: true,
            });
            assert!((MODEL.wrap)(py, doc, None, None).is_err());
            assert!((MODEL.class)(py).is(py.get_type::<pyo3::types::PyDict>()));
            // a const fn only ever runs in `static` initialisers otherwise
            assert!(Model::unregistered().into_inner().is_null());
            assert!((MODEL.view)(&py.None().into_bound(py)).is_none());
            assert!((MODEL.rebind)(&py.None().into_bound(py), None).is_err());
        });
    }
}
