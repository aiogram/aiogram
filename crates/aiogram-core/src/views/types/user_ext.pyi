# Stub fragment of user_ext.rs (D11, B-10). The class body is copied verbatim to the end of
# `class User` in aiogram/_core/views.pyi (tests/test_core/test_views_ext.py checks it); C-14
# merges fragments into the generated stubs.
class User:
    @property
    def full_name(self) -> str:
        """``first_name``, then ``last_name`` when it is not empty."""
    def mention_html(self, name: str | None = None) -> str:
        """An HTML link to the user (``tg://user?id=...``); ``name`` (default ``full_name``) is
        escaped."""
