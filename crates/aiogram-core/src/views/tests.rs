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
