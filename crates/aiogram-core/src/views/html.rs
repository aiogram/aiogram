//! Minimal Telegram HTML rendering for the `*_ext.rs` helpers (B-10): `html.escape` and 3.x
//! `html_decoration.unparse` over the Rust entity list, in UTF-16 units. Class-independent;
//! D-17's entity kernel (PD-15) replaces it.

use crate::generated::enums::MessageEntityType as T;
use crate::generated::types::MessageEntity;

/// `html.escape(s, quote=attr)` appended to `out`.
pub(crate) fn escape(out: &mut String, s: &str, attr: bool) {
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
    /// What closes the entity on pop; `None`: escape what it rendered (an unknown type).
    close: Option<&'static str>,
    /// Where the entity's output starts in the shared buffer.
    mark: usize,
}

/// 3.x `html_decoration.unparse(text, entities)`, the same output on every input, overlapping
/// entities included. A negative offset or length, a slice that splits a surrogate pair and a
/// `text_mention` without `user` are errors.
///
/// One output buffer: an entity's open tag is written on descent and its close tag on pop, so
/// the cost is linear in the output (only an unknown type re-escapes what it wraps, as 3.x).
pub(crate) fn unparse_html(text: &str, entities: &[MessageEntity]) -> Result<String, String> {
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

    let mut out = String::with_capacity(text.len());
    let mut top = Frame {
        next: 0,
        hi: sorted.len(),
        cursor: 0,
        length: units.len(),
        close: None,
        mark: 0,
    };
    let mut parents = Vec::new();
    loop {
        if top.next < top.hi {
            let i = top.next;
            let (start, end, e) = sorted[i];
            // every entity before `next` started before `cursor` (3.x skips those)
            slice(&mut out, top.cursor, start)?;
            top.cursor = end;
            // 3.x `sub_entities`: the following entities that start before `end`
            let k = i + 1 + sorted[i + 1..top.hi].partition_point(|&(s, _, _)| s < end);
            top.next = k;
            let mark = out.len();
            let close = open(&mut out, e)?;
            let child = Frame {
                next: i + 1,
                hi: k,
                cursor: start,
                // 3.x `length = length or len(text)`
                length: if end == 0 { units.len() } else { end },
                close,
                mark,
            };
            parents.push(std::mem::replace(&mut top, child));
        } else {
            if top.cursor < top.length {
                slice(&mut out, top.cursor, top.length)?;
            }
            let Some(parent) = parents.pop() else {
                return Ok(out);
            };
            match top.close {
                Some(close) => out.push_str(close),
                None => {
                    let inner = out.split_off(top.mark);
                    escape(&mut out, &inner, false);
                }
            }
            top = parent;
        }
    }
}

/// The opening half of 3.x `HtmlDecoration.apply_entity` for `e`; returns the closing half
/// (`None`: a type 3.x does not know, whose rendered content it quotes).
fn open(out: &mut String, e: &MessageEntity) -> Result<Option<&'static str>, String> {
    let cold = e.cold.as_deref();
    let simple = |out: &mut String, name: &str, close: &'static str| {
        tag(out, name, &[]);
        Ok(Some(close))
    };
    match &e.r#type {
        T::BotCommand
        | T::Url
        | T::Mention
        | T::PhoneNumber
        | T::Hashtag
        | T::Cashtag
        | T::Email
        | T::BankCardNumber
        | T::TonAddress => Ok(Some("")),
        T::Bold => simple(out, "b", "</b>"),
        T::Italic => simple(out, "i", "</i>"),
        T::Code => simple(out, "code", "</code>"),
        T::Underline => simple(out, "u", "</u>"),
        T::Strikethrough => simple(out, "s", "</s>"),
        T::Spoiler => simple(out, "tg-spoiler", "</tg-spoiler>"),
        T::Blockquote => simple(out, "blockquote", "</blockquote>"),
        T::ExpandableBlockquote => simple(out, "blockquote expandable", "</blockquote>"),
        T::Pre => match cold
            .and_then(|c| c.language.as_deref())
            .filter(|l| !l.is_empty())
        {
            Some(language) => {
                out.push_str("<pre>");
                tag(out, "code", &[("class", &format!("language-{language}"))]);
                Ok(Some("</code></pre>"))
            }
            None => simple(out, "pre", "</pre>"),
        },
        T::TextMention => {
            let user = cold.and_then(|c| c.user.as_ref());
            let user = user.ok_or("a text_mention entity has no user")?;
            tag(out, "a", &[("href", &format!("tg://user?id={}", user.id))]);
            Ok(Some("</a>"))
        }
        T::TextLink => {
            // 3.x renders a missing value as `str(None)`
            let url = cold.and_then(|c| c.url.as_deref()).unwrap_or("None");
            tag(out, "a", &[("href", url)]);
            Ok(Some("</a>"))
        }
        T::CustomEmoji => {
            let id = cold.and_then(|c| c.custom_emoji_id.as_deref());
            tag(out, "tg-emoji", &[("emoji-id", id.unwrap_or("None"))]);
            Ok(Some("</tg-emoji>"))
        }
        T::DateTime => {
            let unix = cold.and_then(|c| c.unix_time);
            let unix = unix.map_or_else(|| "None".to_owned(), |t| t.to_string());
            let format = cold.and_then(|c| c.date_time_format.as_deref());
            match format.filter(|f| !f.is_empty()) {
                Some(format) => tag(out, "tg-time", &[("unix", &unix), ("format", format)]),
                None => tag(out, "tg-time", &[("unix", &unix)]),
            }
            Ok(Some("</tg-time>"))
        }
        T::Unknown(_) => Ok(None),
    }
}

/// `<name k="v"…>`, attribute values escaped as `html.escape`.
fn tag(out: &mut String, name: &str, attrs: &[(&str, &str)]) {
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
}
