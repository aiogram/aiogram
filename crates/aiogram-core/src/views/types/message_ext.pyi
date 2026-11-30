# Stub fragment of message_ext.rs (D11, B-10). The class body is copied verbatim to the end of
# `class Message` in aiogram/_core/views.pyi (tests/test_core/test_views_ext.py checks it); C-14
# merges fragments into the generated stubs.
class Message:
    @property
    def html_text(self) -> str:
        """The text (else the caption) with its entities as Telegram HTML, as 3.x
        ``html_decoration`` renders it; ``ValueError`` for a malformed entity."""
