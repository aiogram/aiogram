# Hand-written stub of the native submodule `aiogram._core.encoder`
# (crates/aiogram-core/src/encoder), checked against the built module by `make stubtest`
# (PD-36): the B spike's request encoder (05 §2.1), not wired (PD-03).
from collections.abc import Callable, Sequence
from typing import Any, final

from aiogram.client.default import DefaultBotProperties
from aiogram.types import InputFile

from .methods import SendMessage, _ValueProbe
from .views import MessageEntity

__all__ = ["Defaults", "JsonBody", "Multipart", "encode"]

@final
class Defaults:
    """A ``DefaultBotProperties`` read once per bot: ``Default(name)`` resolves here."""
    def __new__(cls, properties: DefaultBotProperties | None = None) -> Defaults: ...

@final
class JsonBody:
    """A request body with no files (``application/json``)."""
    @property
    def data(self) -> bytes: ...

@final
class Multipart:
    """A request body with files: form fields, and the files by their ``attach://`` name."""
    @property
    def fields(self) -> tuple[tuple[str, str], ...]: ...
    @property
    def files(self) -> tuple[tuple[str, InputFile], ...]: ...

def encode(
    method: SendMessage | _ValueProbe,
    defaults: Defaults | None = None,
    *,
    render: Callable[[Any], tuple[str, Sequence[MessageEntity | dict[str, Any]] | None]]
    | None = None,
    now: float | None = None,
) -> JsonBody | Multipart:
    """The request body of ``method``. A lazy text is rendered exactly once, by ``render(obj)``
    or else ``obj.__aiogram_render__(None)`` (D117); ``now`` (unix time) is the clock of
    ``timedelta`` values (PD-11)."""
