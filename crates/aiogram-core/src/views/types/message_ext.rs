//! `Message` helpers (D11), ported from 3.x `aiogram/types/message.py`. Stub: `message_ext.pyi`.
//!
//! `html_text` runs a minimal HTML unparse over the Rust entity list. D-17's entity kernel
//! (PD-15) replaces it.

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

use super::PyMessage;
use crate::generated::enums::MessageEntityType as T;
use crate::generated::types::MessageEntity;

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
}

/// `html.escape(s, quote=attr)` appended to `out`.
pub(super) fn escape(out: &mut String, s: &str, attr: bool) {
    for c in s.chars() {
        match c {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '"' if attr => out.push_str("&quot;"),
            '\'' if attr => out.push_str("&#x27;"),
            c => out.push(c),
        }
    }
}

/// One call of 3.x `TextDecoration._unparse_entities`, kept on an explicit stack.
///
/// Its entities are `sorted[next..hi]`: the ones after the parent's entity that start before
/// the parent's end, a contiguous range of the offset-sorted list.
struct Frame {
    next: usize,
    hi: usize,
    /// 3.x `offset`: the UTF-16 position rendered up to.
    cursor: usize,
    /// 3.x `length`: where this call's text ends.
    length: usize,
    /// The entity that wraps this call's output (unused for the root).
    entity: usize,
    out: String,
}

/// 3.x `html_decoration.unparse(text, entities)`, the same output on every input, overlapping
/// entities included. A negative offset or length, a slice that splits a surrogate pair and a
/// `text_mention` without `user` are errors.
fn unparse_html(text: &str, entities: &[MessageEntity]) -> Result<String, String> {
    let units: Vec<u16> = text.encode_utf16().collect();
    let mut sorted = Vec::with_capacity(entities.len());
    for e in entities {
        let (Ok(start), Ok(len)) = (usize::try_from(e.offset), usize::try_from(e.length)) else {
            return Err(format!(
                "entity offset {} / length {} is negative",
                e.offset, e.length
            ));
        };
        sorted.push((start, start + len, e));
    }
    // stable: entities at one offset keep their order, as 3.x `sorted`
    sorted.sort_by_key(|&(start, _, _)| start);
    let slice = |out: &mut String, from: usize, to: usize| -> Result<(), String> {
        let (from, to) = (from.min(units.len()), to.min(units.len()));
        if from < to {
            let part = String::from_utf16(&units[from..to])
                .map_err(|_| format!("entity boundary {from}..{to} splits a surrogate pair"))?;
            escape(out, &part, false);
        }
        Ok(())
    };

    let mut top = Frame {
        next: 0,
        hi: sorted.len(),
        cursor: 0,
        length: units.len(),
        entity: 0,
        out: String::new(),
    };
    let mut parents = Vec::new();
    loop {
        if top.next < top.hi {
            let i = top.next;
            let (start, end, _) = sorted[i];
            // every entity before `next` started before `cursor` (3.x skips those)
            slice(&mut top.out, top.cursor, start)?;
            top.cursor = end;
            // 3.x `sub_entities`: the following entities that start before `end`
            let k = i + 1 + sorted[i + 1..top.hi].partition_point(|&(s, _, _)| s < end);
            top.next = k;
            let child = Frame {
                next: i + 1,
                hi: k,
                cursor: start,
                // 3.x `length = length or len(text)`
                length: if end == 0 { units.len() } else { end },
                entity: i,
                out: String::new(),
            };
            parents.push(std::mem::replace(&mut top, child));
        } else {
            if top.cursor < top.length {
                slice(&mut top.out, top.cursor, top.length)?;
            }
            let Some(mut parent) = parents.pop() else {
                return Ok(top.out);
            };
            apply(&mut parent.out, sorted[top.entity].2, &top.out)?;
            top = parent;
        }
    }
}

/// 3.x `HtmlDecoration.apply_entity`: `inner` (already rendered) wrapped for `e`.
fn apply(out: &mut String, e: &MessageEntity, inner: &str) -> Result<(), String> {
    let cold = e.cold.as_deref();
    let simple = match &e.r#type {
        T::BotCommand
        | T::Url
        | T::Mention
        | T::PhoneNumber
        | T::Hashtag
        | T::Cashtag
        | T::Email
        | T::BankCardNumber
        | T::TonAddress => {
            out.push_str(inner);
            return Ok(());
        }
        T::Bold => "b",
        T::Italic => "i",
        T::Code => "code",
        T::Underline => "u",
        T::Strikethrough => "s",
        T::Spoiler => "tg-spoiler",
        T::Blockquote => "blockquote",
        T::ExpandableBlockquote => {
            out.push_str("<blockquote expandable>");
            out.push_str(inner);
            out.push_str("</blockquote>");
            return Ok(());
        }
        T::Pre => {
            match cold
                .and_then(|c| c.language.as_deref())
                .filter(|l| !l.is_empty())
            {
                Some(language) => {
                    out.push_str("<pre>");
                    tag(
                        out,
                        "code",
                        &[("class", &format!("language-{language}"))],
                        inner,
                    );
                    out.push_str("</pre>");
                }
                None => tag(out, "pre", &[], inner),
            }
            return Ok(());
        }
        T::TextMention => {
            let user = cold.and_then(|c| c.user.as_ref());
            let user = user.ok_or("a text_mention entity has no user")?;
            let href = format!("tg://user?id={}", user.id);
            tag(out, "a", &[("href", &href)], inner);
            return Ok(());
        }
        T::TextLink => {
            // 3.x renders a missing value as `str(None)`
            let url = cold.and_then(|c| c.url.as_deref()).unwrap_or("None");
            tag(out, "a", &[("href", url)], inner);
            return Ok(());
        }
        T::CustomEmoji => {
            let id = cold.and_then(|c| c.custom_emoji_id.as_deref());
            tag(
                out,
                "tg-emoji",
                &[("emoji-id", id.unwrap_or("None"))],
                inner,
            );
            return Ok(());
        }
        T::DateTime => {
            let unix = cold.and_then(|c| c.unix_time);
            let unix = unix.map_or_else(|| "None".to_owned(), |t| t.to_string());
            let format = cold.and_then(|c| c.date_time_format.as_deref());
            match format.filter(|f| !f.is_empty()) {
                Some(format) => tag(
                    out,
                    "tg-time",
                    &[("unix", &unix), ("format", format)],
                    inner,
                ),
                None => tag(out, "tg-time", &[("unix", &unix)], inner),
            }
            return Ok(());
        }
        // 3.x quotes the rendered inner text of a type it does not know
        T::Unknown(_) => {
            escape(out, inner, false);
            return Ok(());
        }
    };
    tag(out, simple, &[], inner);
    Ok(())
}

/// `<name k="v"…>inner</name>`, attribute values escaped as `html.escape`.
fn tag(out: &mut String, name: &str, attrs: &[(&str, &str)], inner: &str) {
    out.push('<');
    out.push_str(name);
    for (key, value) in attrs {
        out.push(' ');
        out.push_str(key);
        out.push_str("=\"");
        escape(out, value, true);
        out.push('"');
    }
    out.push('>');
    out.push_str(inner);
    out.push_str("</");
    out.push_str(name);
    out.push('>');
}
