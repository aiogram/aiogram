//! `InlineKeyboardMarkup` and `InlineKeyboardButton` views.

use crate::views::model::Kid;
use pyo3::prelude::*;
use pyo3::types::PyTuple;

use super::view;
use crate::generated::types::{
    INLINE_KEYBOARD_BUTTON, INLINE_KEYBOARD_MARKUP, InlineKeyboardButton, InlineKeyboardMarkup,
};
use crate::views::convert;

view!(
    PyInlineKeyboardMarkup(InlineKeyboardMarkup, INLINE_KEYBOARD_MARKUP, 1),
    "InlineKeyboardMarkup",
    model = INLINE_KEYBOARD_MARKUP_MODEL,
    kids = [(
        0,
        Kid::List(&Kid::List(&Kid::Obj(&INLINE_KEYBOARD_BUTTON_MODEL)))
    ),],
    consts = [],
    sig = "(*, inline_keyboard, force_reply=None, **extras)",
    {
        /// Rows of buttons: a tuple of tuples (D106).
        #[getter]
        fn inline_keyboard<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            let view = &self.0;
            view.cached(py, 0, || {
                let Some(rows) = view.node.each(|m| Some(&m.inline_keyboard[..])) else {
                    return Ok(None);
                };
                let rows = rows
                    .iter()
                    .map(|row| {
                        let buttons = row.each(|r| Some(&r[..])).unwrap_or_default();
                        view.wrap_all(py, buttons, PyInlineKeyboardButton)
                    })
                    .collect::<PyResult<Vec<_>>>()?;
                Ok(Some(PyTuple::new(py, rows)?.into_any()))
            })
        }

        #[getter]
        fn force_reply(&self) -> Option<bool> {
            self.0.data().force_reply
        }
    }
);

view!(
    PyInlineKeyboardButton(InlineKeyboardButton, INLINE_KEYBOARD_BUTTON, 1),
    "InlineKeyboardButton",
    model = INLINE_KEYBOARD_BUTTON_MODEL,
    kids = [],
    consts = [],
    sig = "(*, text, icon_custom_emoji_id=None, style=None, url=None, callback_data=None, web_app=None, login_url=None, switch_inline_query=None, switch_inline_query_current_chat=None, switch_inline_query_chosen_chat=None, copy_text=None, callback_game=None, pay=None, disabled=None, **extras)",
    {
        #[getter]
        fn text<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 0, |b| Some(&b.text))
        }

        #[getter]
        fn icon_custom_emoji_id<'py>(
            &self,
            py: Python<'py>,
        ) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0
                .str(py, 1, |b| b.cold.as_ref()?.icon_custom_emoji_id.as_deref())
        }

        #[getter]
        fn style<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 2, |b| b.cold.as_ref()?.style.as_deref())
        }

        #[getter]
        fn url<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 3, |b| b.url.as_deref())
        }

        #[getter]
        fn callback_data<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 4, |b| b.callback_data.as_deref())
        }

        #[getter]
        fn web_app(&self) -> PyResult<()> {
            Err(convert::opaque("InlineKeyboardButton", "web_app"))
        }

        #[getter]
        fn login_url(&self) -> PyResult<()> {
            Err(convert::opaque("InlineKeyboardButton", "login_url"))
        }

        #[getter]
        fn switch_inline_query<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0
                .str(py, 7, |b| b.cold.as_ref()?.switch_inline_query.as_deref())
        }

        #[getter]
        fn switch_inline_query_current_chat<'py>(
            &self,
            py: Python<'py>,
        ) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 8, |b| {
                b.cold.as_ref()?.switch_inline_query_current_chat.as_deref()
            })
        }

        #[getter]
        fn switch_inline_query_chosen_chat(&self) -> PyResult<()> {
            Err(convert::opaque(
                "InlineKeyboardButton",
                "switch_inline_query_chosen_chat",
            ))
        }

        #[getter]
        fn copy_text(&self) -> PyResult<()> {
            Err(convert::opaque("InlineKeyboardButton", "copy_text"))
        }

        #[getter]
        fn callback_game(&self) -> PyResult<()> {
            Err(convert::opaque("InlineKeyboardButton", "callback_game"))
        }

        #[getter]
        fn pay(&self) -> Option<bool> {
            self.0.data().cold.as_ref()?.pay
        }

        #[getter]
        fn disabled(&self) -> PyResult<()> {
            Err(convert::opaque("InlineKeyboardButton", "disabled"))
        }
    }
);
