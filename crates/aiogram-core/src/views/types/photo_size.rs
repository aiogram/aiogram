//! `PhotoSize` view.

use pyo3::prelude::*;

use super::view;
use crate::generated::types::{PHOTO_SIZE, PhotoSize};

view!(
    PyPhotoSize(PhotoSize, PHOTO_SIZE, 1),
    "PhotoSize",
    model = PHOTO_SIZE_MODEL,
    kids = [],
    consts = [],
    sig = "(*, file_id, file_unique_id, width, height, file_size=None, **extras)",
    {
        #[getter]
        fn file_id<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 0, |p| Some(&p.file_id))
        }

        #[getter]
        fn file_unique_id<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 1, |p| Some(&p.file_unique_id))
        }

        #[getter]
        fn width(&self) -> i32 {
            self.0.data().width
        }

        #[getter]
        fn height(&self) -> i32 {
            self.0.data().height
        }

        #[getter]
        fn file_size(&self) -> Option<i64> {
            self.0.data().file_size
        }
    }
);
