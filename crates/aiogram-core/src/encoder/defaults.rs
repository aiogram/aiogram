//! The per-bot snapshot of `DefaultBotProperties` (05 §2.1, PD-20) and the bot defaults of the
//! spike types' fields.

use pyo3::prelude::*;
use pyo3::types::{PyDict, PyString};

use super::value::{Resolve, Writer};

/// `DefaultBotProperties` as JSON, read once per bot: `Default(name)` resolves here.
#[pyclass(frozen, module = "aiogram._core.encoder")]
pub(crate) struct Defaults {
    /// (name, JSON value)
    values: Box<[(String, Box<[u8]>)]>,
}

impl Defaults {
    pub(crate) fn json(&self, name: &str) -> Option<&[u8]> {
        self.values
            .iter()
            .find(|(n, _)| n == name)
            .map(|(_, json)| &**json)
    }
}

#[pymethods]
impl Defaults {
    /// Reads every field of `properties` (a `DefaultBotProperties`; `None`: no defaults). A
    /// nested `Default(...)` (a `link_preview` built with sentinels) resolves against the same
    /// object, as 3.x resolves it on every request.
    #[new]
    #[pyo3(signature = (properties = None))]
    fn new(properties: Option<&Bound<'_, PyAny>>) -> PyResult<Self> {
        let Some(props) = properties.filter(|p| !p.is_none()) else {
            return Ok(Self {
                values: Box::new([]),
            });
        };
        let py = props.py();
        let fields = props
            .getattr(pyo3::intern!(py, "__dataclass_fields__"))?
            .cast_into::<PyDict>()?;
        let mut values = Vec::new();
        for name in fields.keys() {
            let name = name.cast::<PyString>()?.to_str()?.to_owned();
            let value = props.getattr(name.as_str())?;
            let mut writer = Writer {
                resolve: Resolve::Props(props),
                now: None,
                files: Vec::new(),
            };
            let mut json = Vec::new();
            if writer.value(&value, &mut json, 0)? {
                values.push((name, json.into_boxed_slice()));
            }
        }
        Ok(Self {
            values: values.into(),
        })
    }
}

/// The bot defaults of the spike types' fields (`defaults.toml`): `(wire name, Default name)`.
/// An absent field gets the bot value, as 3.x resolves the `Default(...)` its models hold.
// ponytail: hand-written for the two spike types that have any; C-20 emits it from the overlay
pub(crate) fn type_defaults(model: &str) -> &'static [(&'static str, &'static str)] {
    match model {
        "ReplyParameters" => &[
            ("allow_sending_without_reply", "allow_sending_without_reply"),
            ("quote_parse_mode", "parse_mode"),
        ],
        "LinkPreviewOptions" => &[
            ("is_disabled", "link_preview_is_disabled"),
            ("prefer_small_media", "link_preview_prefer_small_media"),
            ("prefer_large_media", "link_preview_prefer_large_media"),
            ("show_above_text", "link_preview_show_above_text"),
        ],
        _ => &[],
    }
}
