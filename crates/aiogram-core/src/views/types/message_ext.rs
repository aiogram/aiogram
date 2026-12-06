//! `Message` helpers (D11), ported from 3.x `aiogram/types/message.py`. Stub: `message_ext.pyi`.
//!
//! `html_text` runs the minimal HTML unparse of [`crate::views::html`]. `answer` is the
//! hand-written stand-in for the C-07 / C-20 generated shortcut (B-09).

use pyo3::exceptions::{PyRuntimeError, PyTypeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::PyDict;

use super::PyMessage;
use crate::decode::cold_get;
use crate::generated::methods::SendMessage;
use crate::generated::types::{MessageCold as C, message_field as F};
use crate::views::canon;
use crate::views::html::unparse_html;

/// What `answer` fills from the message, as 3.x `Message.answer` does.
const FILLED: [&str; 4] = [
    "chat_id",
    "message_thread_id",
    "business_connection_id",
    "direct_messages_topic_id",
];

#[pymethods]
impl PyMessage {
    /// The text (else the caption) with its entities as Telegram HTML, as 3.x `html_decoration`
    /// renders it.
    #[getter]
    fn html_text(&self) -> PyResult<String> {
        let m = self.0.data();
        // 3.x: `text or caption or ""` and `entities or caption_entities or []`, chosen apart
        let text = match m.text.as_deref() {
            Some(text) if !text.is_empty() => text,
            _ => m.caption.as_deref().unwrap_or(""),
        };
        let entities = match m.entities.as_deref() {
            Some(entities) if !entities.is_empty() => entities,
            _ => m.caption_entities.as_deref().unwrap_or(&[]),
        };
        unparse_html(text, entities).map_err(PyValueError::new_err)
    }

    /// `SendMessage` to this message's chat, sent by its bot: returns `bot(method)` (the
    /// coroutine), never awaited here (01 §3.4). Keyword-only (D100).
    #[pyo3(
        signature = (**kwargs),
        text_signature = "($self, *, text, parse_mode=..., entities=None, link_preview_options=..., \
                          disable_notification=None, protect_content=..., allow_paid_broadcast=None, \
                          message_effect_id=None, suggested_post_parameters=None, reply_parameters=None, \
                          reply_markup=None, ephemeral_message_parameters=None)"
    )]
    fn answer<'py>(
        &self,
        py: Python<'py>,
        kwargs: Option<&Bound<'py, PyDict>>,
    ) -> PyResult<Bound<'py, PyAny>> {
        let bot = self.0.bot(py).ok_or_else(|| {
            PyRuntimeError::new_err(
                "Message.answer: the message is not bound to a bot (D103: decode it with one, \
                 or use .as_(bot))",
            )
        })?;
        let params = PyDict::new(py);
        if let Some(kwargs) = kwargs {
            for key in FILLED {
                if kwargs.contains(key)? {
                    return Err(PyTypeError::new_err(format!(
                        "Message.answer() got an unexpected keyword argument '{key}' \
                         (it is filled from the message)"
                    )));
                }
            }
            params.update(kwargs.as_mapping())?;
        }
        let m = self.0.data();
        params.set_item("chat_id", m.chat.id)?;
        if let (Some(C::IsTopicMessage(true)), Some(id)) =
            (cold_get(&m.cold, F::IS_TOPIC_MESSAGE), m.message_thread_id)
        {
            params.set_item("message_thread_id", id)?;
        }
        if let Some(C::BusinessConnectionId(id)) = cold_get(&m.cold, F::BUSINESS_CONNECTION_ID) {
            params.set_item("business_connection_id", &**id)?;
        }
        // `direct_messages_topic` is outside the spike set (opaque): read its `topic_id` raw
        if let Some(C::Opaque(_, raw)) = cold_get(&m.cold, F::DIRECT_MESSAGES_TOPIC)
            && let Some(topic) = raw.slice(&self.0.node.doc().raw)
            && let Some(id) = canon::selector(topic, "topic_id")
                .and_then(|v| std::str::from_utf8(&v).ok()?.parse::<i64>().ok())
        {
            params.set_item("direct_messages_topic_id", id)?;
        }
        let method = py.get_type::<SendMessage>().call((), Some(&params))?;
        bot.call1((method,))
    }
}
