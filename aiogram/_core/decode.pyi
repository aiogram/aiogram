# Hand-written stub of the native submodule `aiogram._core.decode` (crates/aiogram-core/src/views/
# decode.rs), checked against the built module by `make stubtest` (PD-36): the decode entry points
# of the B spike (not wired, PD-03).
from typing import Any, final

from .methods import SendMessage
from .views import Message, Update

__all__ = [
    "ApiErrorResponse",
    "ResponseDecodeError",
    "UpdateDecodeError",
    "decode_response",
    "decode_update",
    "decode_updates_response",
]

@final
class ApiErrorResponse(Exception):
    """``{"ok": false}``: ``args`` is ``(error_code, description, parameters)``."""
    @property
    def error_code(self) -> int | None: ...
    @property
    def description(self) -> str | None: ...
    @property
    def parameters(self) -> dict[str, Any] | None: ...

@final
class ResponseDecodeError(ValueError):
    """A response body that does not decode."""
    @property
    def raw(self) -> bytes:
        """The received body."""

@final
class UpdateDecodeError(ValueError):
    """An update that did not decode (10 Layer 2): ``Update.decode_error``."""
    @property
    def path(self) -> str:
        """The JSON path of the failure (``message.entities[2].type``); empty for the root."""
    @property
    def message(self) -> str:
        """What failed, without the path."""
    @property
    def raw(self) -> bytes:
        """The update's received bytes."""
    @property
    def update_id(self) -> int | None: ...

def decode_update(raw: bytes, bot: Any = None) -> Update:
    """Decode one update body; a failure is an ``Update`` with ``decode_error`` set."""

def decode_updates_response(raw: bytes, bot: Any = None) -> tuple[Update, ...]:
    """Decode a ``getUpdates`` response, each update isolated; ``ValueError`` for a failed body."""

def decode_response(method: type[SendMessage], raw: bytes, bot: Any = None) -> Message:
    """Decode a method response as its return type, bound to ``bot``; ``ApiErrorResponse`` for
    ``{"ok": false}``, ``ResponseDecodeError`` for a body that does not decode."""
