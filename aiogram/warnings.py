"""aiogram warning categories (the counterpart of :mod:`aiogram.exceptions`)."""

from aiogram.utils.warnings import AiogramWarning

__all__ = ["AiogramUnknownParameterWarning", "AiogramWarning"]


class AiogramUnknownParameterWarning(AiogramWarning):
    """A keyword argument that is no parameter of a Bot API method (D99).

    The value is forwarded to Telegram as it is, and the warning fires once per
    ``(method, name)``. It catches typos; silence it by category for a parameter Telegram
    added after this aiogram release.
    """
