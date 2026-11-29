//! `MessageEntity` view.

use super::user::USER_MODEL;
use crate::views::model::Kid;
use pyo3::prelude::*;
use pyo3::types::PyString;

use super::{PyUser, view};
use crate::generated::enums::MessageEntityType;
use crate::generated::types::{MESSAGE_ENTITY, MessageEntity};
use crate::views::convert::{self, Strings};

static ENTITY_TYPE: Strings = Strings::new();

view!(
    PyMessageEntity(MessageEntity, MESSAGE_ENTITY, 1),
    "MessageEntity",
    model = MESSAGE_ENTITY_MODEL,
    kids = [(4, Kid::Obj(&USER_MODEL)),],
    consts = [],
    sig = "(*, type, offset, length, url=None, user=None, language=None, custom_emoji_id=None, unix_time=None, date_time_format=None, **extras)",
    {
        #[getter(r#type)]
        fn kind<'py>(&self, py: Python<'py>) -> Bound<'py, PyString> {
            let value = &self.0.data().r#type;
            let unknown = match value {
                MessageEntityType::Unknown(value) => Some(&**value),
                _ => None,
            };
            convert::wire_enum(py, &ENTITY_TYPE, value, unknown)
        }

        #[getter]
        fn offset(&self) -> i32 {
            self.0.data().offset
        }

        #[getter]
        fn length(&self) -> i32 {
            self.0.data().length
        }

        #[getter]
        fn url<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 3, |e| e.cold.as_ref()?.url.as_deref())
        }

        #[getter]
        fn user<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0
                .obj(py, 4, |e| e.cold.as_ref()?.user.as_ref(), PyUser)
        }

        #[getter]
        fn language<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 5, |e| e.cold.as_ref()?.language.as_deref())
        }

        #[getter]
        fn custom_emoji_id<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0
                .str(py, 6, |e| e.cold.as_ref()?.custom_emoji_id.as_deref())
        }

        #[getter]
        fn unix_time(&self) -> Option<i64> {
            self.0.data().cold.as_ref()?.unix_time
        }

        #[getter]
        fn date_time_format<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0
                .str(py, 8, |e| e.cold.as_ref()?.date_time_format.as_deref())
        }
    }
);
