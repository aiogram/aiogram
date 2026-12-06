"""
Optional typed-FSM-data adapters for third-party model libraries (D30): pydantic, attrs and
msgspec. Register one on the dispatcher, then use its models as FSM data::

    dp = Dispatcher(fsm_data_adapters=[PydanticAdapter()])
    form = await state.get_data(OrderForm)

aiogram does not depend on these libraries (D14): importing this package imports none of them.
Each adapter lives in a module named after its library (``adapters.pydantic``, ``adapters.attrs``,
``adapters.msgspec``), which imports the library and raises ``ImportError`` with an install hint
when it is missing; the package loads that module on the first access to the adapter's name.
``from aiogram.fsm.data.adapters import *`` therefore needs all three libraries: import the
adapters by name.

What a typed patch writes (``update_data(form)``, D115) differs per library, because each one
records "explicitly set" differently:

- pydantic: the fields in ``model_fields_set`` (constructor arguments, keys present on load);
- attrs: not recorded, so ``update_data(form)`` raises ``TypeError`` (as for dataclasses); use
  ``update_data(Form, **patch)`` or ``set_data(form)``;
- msgspec: every field whose value is not ``msgspec.UNSET``. A field with any other default is
  always written: declare patch fields as ``T | msgspec.UnsetType = msgspec.UNSET``.

``update_data(Form, field=value)`` checks each value against the field's type and constraints
in all three. Model-level hooks that need the whole object (pydantic field and model validators,
serializers) run on the load that ``update_data`` returns.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from aiogram.fsm.data.adapters.attrs import AttrsAdapter
    from aiogram.fsm.data.adapters.msgspec import MsgspecAdapter
    from aiogram.fsm.data.adapters.pydantic import PydanticAdapter

__all__ = ["AttrsAdapter", "MsgspecAdapter", "PydanticAdapter"]

_MODULES = {"AttrsAdapter": "attrs", "MsgspecAdapter": "msgspec", "PydanticAdapter": "pydantic"}


def __getattr__(name: str) -> Any:
    module = _MODULES.get(name)
    if module is None:
        msg = f"module {__name__!r} has no attribute {name!r}"
        raise AttributeError(msg)
    return getattr(importlib.import_module(f"{__name__}.{module}"), name)


def _missing(module: str, adapter: str) -> ImportError:
    return ImportError(f"{adapter} needs {module}: pip install {module}", name=module)


def _unknown(tp: type, name: str) -> TypeError:
    return TypeError(f"{tp.__qualname__} has no field {name!r}")
