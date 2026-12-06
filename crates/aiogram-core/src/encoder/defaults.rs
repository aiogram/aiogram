//! The per-bot snapshot of `DefaultBotProperties` (05 §2.1, PD-20). The fields that take a bot
//! default are listed per type in `Model::bot_defaults`.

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
