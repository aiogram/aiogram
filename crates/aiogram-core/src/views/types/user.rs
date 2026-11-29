//! `User` view.

use pyo3::prelude::*;
use pyo3::types::PyString;

use super::view;
use crate::generated::types::{USER, User};
use crate::views::convert;

view!(
    PyUser(User, USER, 1),
    "User",
    model = USER_MODEL,
    kids = [],
    consts = [],
    sig = "(*, id, is_bot, first_name, last_name=None, username=None, language_code=None, is_premium=None, added_to_attachment_menu=None, **extras)",
    {
        #[getter]
        fn id(&self) -> i64 {
            self.0.data().id
        }

        #[getter]
        fn is_bot(&self) -> bool {
            self.0.data().is_bot
        }

        #[getter]
        fn first_name<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 2, |u| Some(&u.first_name))
        }

        #[getter]
        fn last_name<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 3, |u| u.last_name.as_deref())
        }

        #[getter]
        fn username<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
            self.0.str(py, 4, |u| u.username.as_deref())
        }

        #[getter]
        fn language_code<'py>(&self, py: Python<'py>) -> Option<Bound<'py, PyString>> {
            self.0
                .data()
                .language_code
                .as_ref()
                .map(|code| convert::istr(py, code))
        }

        #[getter]
        fn is_premium(&self) -> Option<bool> {
            self.0.data().is_premium
        }

        #[getter]
        fn added_to_attachment_menu(&self) -> Option<bool> {
            self.0.data().added_to_attachment_menu
        }
    }
);
