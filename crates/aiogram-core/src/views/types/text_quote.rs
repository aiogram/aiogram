//! `TextQuote` view.

use super::message_entity::MESSAGE_ENTITY_MODEL;
use crate::views::model::Kid;
use pyo3::prelude::*;

use super::{PyMessageEntity, view};
use crate::generated::types::{TEXT_QUOTE, TextQuote};
use crate::views::convert;

view!(
    PyTextQuote(TextQuote, TEXT_QUOTE, 1),
    "TextQuote",
    model = TEXT_QUOTE_MODEL,
    kids = [(2, Kid::List(&Kid::Obj(&MESSAGE_ENTITY_MODEL))),],
    consts = [],
    sig = "(*, text, position, entities=None, is_manual=None, rich_texts=None, **extras)",
    {
        #[getter]
        fn text<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 0, |q| Some(&q.text))
        }

        #[getter]
        fn position(&self) -> i32 {
            self.0.data().position
        }

        #[getter]
        fn entities<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0
                .tuple(py, 2, |q| q.entities.as_deref(), PyMessageEntity)
        }

        #[getter]
        fn is_manual(&self) -> Option<bool> {
            self.0.data().is_manual
        }

        #[getter]
        fn rich_texts(&self) -> PyResult<()> {
            Err(convert::opaque("TextQuote", "rich_texts"))
        }
    }
);
