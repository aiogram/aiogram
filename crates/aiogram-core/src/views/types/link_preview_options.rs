//! `LinkPreviewOptions` view.

use pyo3::prelude::*;

use super::view;
use crate::generated::types::{LINK_PREVIEW_OPTIONS, LinkPreviewOptions};

view!(
    PyLinkPreviewOptions(LinkPreviewOptions, LINK_PREVIEW_OPTIONS, 1),
    "LinkPreviewOptions",
    model = LINK_PREVIEW_OPTIONS_MODEL,
    kids = [],
    consts = [],
    bot_defaults = [
        (0, "link_preview_is_disabled"),
        (2, "link_preview_prefer_small_media"),
        (3, "link_preview_prefer_large_media"),
        (4, "link_preview_show_above_text"),
    ],
    sig = "(*, is_disabled=..., url=None, prefer_small_media=..., prefer_large_media=..., show_above_text=..., **extras)",
    {
        #[getter]
        fn is_disabled(&self) -> Option<bool> {
            self.0.data().is_disabled
        }

        #[getter]
        fn url<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 1, |o| o.url.as_deref())
        }

        #[getter]
        fn prefer_small_media(&self) -> Option<bool> {
            self.0.data().prefer_small_media
        }

        #[getter]
        fn prefer_large_media(&self) -> Option<bool> {
            self.0.data().prefer_large_media
        }

        #[getter]
        fn show_above_text(&self) -> Option<bool> {
            self.0.data().show_above_text
        }
    }
);
