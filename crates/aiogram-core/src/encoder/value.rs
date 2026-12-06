//! The shared value writer (05 §2.1, B17 as revised by PD-11): one Python value → JSON bytes,
//! with the request rules 3.x `BaseSession.prepare_value` applies.
//!
//! - `Default(name)` → the bot default (absent: nothing is written);
//! - a view → its canonical bytes, plus the bot defaults of its absent defaulted fields; an
//!   explicit `null` on such a field is dropped (it cancels the default, as in 3.x);
//! - `datetime` → `round(timestamp())` half-even (naive = local time);
//! - `timedelta` → `round(now + delta)`, an absolute unix time taken at encode time (PD-11);
//! - `InputFile` → `"attach://fileN"`, the file kept for the multipart body;
//! - a `to_dict()` object → its dict;
//! - `None` inside a dict or list is dropped, as 3.x drops it.
//!
//! Python is called only on values the writer already holds (`timestamp`, `to_dict`, the
//! `Default` name); no Rust lock is held anywhere here (06 §3).

use std::time::{SystemTime, UNIX_EPOCH};

use pyo3::exceptions::{PyAttributeError, PyTypeError, PyValueError};
use pyo3::intern;
use pyo3::prelude::*;
use pyo3::types::{
    PyBool, PyDateTime, PyDelta, PyDeltaAccess, PyDict, PyFloat, PyInt, PyList, PyString, PyTuple,
};

use super::defaults::Defaults;
use crate::conv::native::{number, string};
use crate::conv::scalars;
use crate::decode::MAX_DEPTH;
use crate::methods::is_input_file;
use crate::views::canon;
use crate::views::encode::{is_default, write_seconds};
use crate::views::model::{TelegramObject, canonical, state, value_error};

/// Where `Default(name)` comes from.
pub(crate) enum Resolve<'a, 'py> {
    /// the per-bot snapshot (`None`: no defaults, every `Default` is dropped)
    Snapshot(Option<&'a Defaults>),
    /// the `DefaultBotProperties` object, while the snapshot itself is built
    Props(&'a Bound<'py, PyAny>),
}

pub(crate) struct Writer<'a, 'py> {
    pub(crate) resolve: Resolve<'a, 'py>,
    /// unix time of `now` for `timedelta` (PD-11); read from the clock on first use
    pub(crate) now: Option<f64>,
    /// the files met so far, by attach name
    pub(crate) files: Vec<(String, Bound<'py, PyAny>)>,
}

impl<'py> Writer<'_, 'py> {
    /// Writes `value`; `false`: nothing was written (`None`, a `Default` with no bot value).
    pub(crate) fn value(
        &mut self,
        value: &Bound<'py, PyAny>,
        out: &mut Vec<u8>,
        depth: u32,
    ) -> PyResult<bool> {
        if depth > u32::from(MAX_DEPTH) {
            return Err(PyValueError::new_err(format!(
                "nesting deeper than {MAX_DEPTH} levels"
            )));
        }
        let py = value.py();
        if let Ok(text) = value.cast::<PyString>() {
            string::write_str(text.to_str()?, out);
        } else if let Ok(flag) = value.cast::<PyBool>() {
            out.extend_from_slice(if flag.is_true() { b"true" } else { b"false" });
        } else if value.is_instance_of::<PyInt>() {
            scalars::write_int(value, out)?;
        } else if value.is_instance_of::<PyFloat>() {
            let number = value.extract::<f64>()?;
            if !number.is_finite() {
                return Err(PyValueError::new_err(format!("{number} is not JSON")));
            }
            number::write_float(number, out);
        } else if value.is_none() {
            return Ok(false);
        } else if value.is_instance_of::<TelegramObject>() {
            self.view(value, out)?;
        } else if let Ok(dict) = value.cast::<PyDict>() {
            out.push(b'{');
            let mut first = true;
            // a snapshot of the items: `to_dict` / `timestamp` may change the dict meanwhile
            for pair in dict.items() {
                let (key, item) = pair.extract::<(Bound<'py, PyAny>, Bound<'py, PyAny>)>()?;
                let key = key
                    .cast::<PyString>()
                    .map_err(|_| PyTypeError::new_err("dict keys must be str"))?;
                let mark = out.len();
                if !first {
                    out.push(b',');
                }
                string::write_str(key.to_str()?, out);
                out.push(b':');
                if self.value(&item, out, depth + 1)? {
                    first = false;
                } else {
                    out.truncate(mark);
                }
            }
            out.push(b'}');
        } else if value.is_instance_of::<PyList>() || value.is_instance_of::<PyTuple>() {
            out.push(b'[');
            let mut first = true;
            for item in value.try_iter()? {
                let mark = out.len();
                if !first {
                    out.push(b',');
                }
                if self.value(&item?, out, depth + 1)? {
                    first = false;
                } else {
                    out.truncate(mark);
                }
            }
            out.push(b']');
        } else if value.is_instance_of::<PyDateTime>() || value.is_instance_of::<PyDelta>() {
            return self.time(value, out);
        } else if is_default(py, value)? {
            let name = value.getattr(intern!(py, "name"))?;
            return self.resolve(name.cast::<PyString>()?.to_str()?, out, depth);
        } else if is_input_file(value)? {
            let name = format!("file{}", self.files.len());
            string::write_str(&format!("attach://{name}"), out);
            self.files.push((name, value.clone()));
        } else if let Resolve::Props(_) = self.resolve
            && value.hasattr(intern!(py, "model_dump"))?
        {
            // a 3.x pydantic value in `DefaultBotProperties` (`link_preview`), as 3.x dumps it
            let kwargs = PyDict::new(py);
            kwargs.set_item("warnings", false)?;
            let dumped = value.call_method(intern!(py, "model_dump"), (), Some(&kwargs))?;
            return self.value(&dumped, out, depth + 1);
        } else if value.hasattr(intern!(py, "to_dict"))? {
            let dict = value.call_method0(intern!(py, "to_dict"))?;
            return self.value(&dict, out, depth + 1);
        } else {
            let name = value
                .get_type()
                .name()
                .map_or_else(|_| "?".to_owned(), |n| n.to_string());
            return Err(PyTypeError::new_err(format!(
                "{name} can't be sent to the Bot API"
            )));
        }
        Ok(true)
    }

    /// A Bot API DateTime: `int`, a `float` rounded half-even, `datetime`, `timedelta`;
    /// `false`: nothing was written (as [`value`](Self::value)).
    pub(crate) fn time(&mut self, value: &Bound<'py, PyAny>, out: &mut Vec<u8>) -> PyResult<bool> {
        let py = value.py();
        let seconds = if let Ok(delta) = value.cast::<PyDelta>() {
            // `total_seconds()` without the call: days and seconds are exact, micros add a fraction
            let whole = f64::from(delta.get_days()) * 86_400.0 + f64::from(delta.get_seconds());
            self.clock() + whole + f64::from(delta.get_microseconds()) / 1e6
        } else if value.is_instance_of::<PyDateTime>() {
            value
                .call_method0(intern!(py, "timestamp"))?
                .extract::<f64>()?
        } else if value.is_instance_of::<PyFloat>() {
            value.extract::<f64>()?
        } else {
            return self.value(value, out, 0);
        };
        write_seconds(seconds, out, "DateTime").map(|()| true)
    }

    fn clock(&mut self) -> f64 {
        *self.now.get_or_insert_with(|| {
            SystemTime::now()
                .duration_since(UNIX_EPOCH)
                .map_or(0.0, |d| d.as_secs_f64())
        })
    }

    /// The bot value of `Default(name)`; `false` when there is none.
    pub(crate) fn resolve(&mut self, name: &str, out: &mut Vec<u8>, depth: u32) -> PyResult<bool> {
        match self.resolve {
            Resolve::Snapshot(defaults) => match defaults.and_then(|d| d.json(name)) {
                Some(json) => {
                    out.extend_from_slice(json);
                    Ok(true)
                }
                None => Ok(false),
            },
            // 3.x `bot.default[name]` is `getattr(self, name, None)`
            Resolve::Props(props) => match props.getattr(name) {
                Ok(value) => self.value(&value, out, depth + 1),
                Err(e) if e.is_instance_of::<PyAttributeError>(props.py()) => Ok(false),
                Err(e) => Err(e),
            },
        }
    }

    /// A view: its canonical bytes, with the bot defaults of its absent defaulted fields
    /// (3.x resolves `Default(...)` inside nested objects, `ReplyParameters.quote_parse_mode`).
    /// An explicit `null` there cancels the default: the member is not sent, as 3.x drops it.
    /// Views nested in it keep no explicit `null` (3.x drops `None` at every level).
    // ponytail: defaults resolve on the view passed as a parameter only, not on views nested in
    // it; C-20 for the rest
    fn view(&mut self, value: &Bound<'py, PyAny>, out: &mut Vec<u8>) -> PyResult<()> {
        let (model, view) = state(value).ok_or_else(|| {
            PyTypeError::new_err("TelegramObject is abstract: use a concrete type")
        })?;
        let mut bytes = canonical(model, view)?;
        // a nested explicit `null` needs the request walk; a plain byte search rules it out
        // ponytail: `null` inside a string costs a second walk too (same output); have
        // `canonical()` report a kept nested null if that ever shows in a profile
        if bytes.windows(4).any(|w| w == b"null") {
            bytes = canon::request(model, &bytes).map_err(value_error)?.into();
        }
        if model.bot_defaults.is_empty() {
            out.extend_from_slice(&bytes);
            return Ok(());
        }
        let members = canon::members(model, &bytes).map_err(value_error)?;
        out.push(b'{');
        let mut first = true;
        for member in &members {
            let raw = bytes.get(member.value.clone()).unwrap_or_default();
            if raw == b"null" && member.id.is_some_and(|id| model.bot_default(id).is_some()) {
                continue;
            }
            if !first {
                out.push(b',');
            }
            first = false;
            string::write_str(&member.key, out);
            out.push(b':');
            out.extend_from_slice(raw);
        }
        for (id, name) in model.bot_defaults {
            if members.iter().any(|member| member.id == Some(*id)) {
                continue;
            }
            let mark = out.len();
            if !first {
                out.push(b',');
            }
            string::write_str(model.table.wire(*id), out);
            out.push(b':');
            if self.resolve(name, out, 0)? {
                first = false;
            } else {
                out.truncate(mark);
            }
        }
        out.push(b'}');
        Ok(())
    }
}
