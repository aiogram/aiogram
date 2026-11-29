# B-10: the `*_ext.rs` helpers in the hand-written stub. Also run against the installed wheel,
# from outside the repository (tests/test_packaging/test_wheel_typing.py).
from typing import assert_type

from aiogram._core.decode import decode_update
from aiogram._core.views import Message, User


def check(user: User, message: Message) -> None:
    assert_type(user.full_name, str)
    assert_type(user.mention_html(), str)
    assert_type(user.mention_html("name"), str)
    assert_type(user.mention_html(name=None), str)
    assert_type(message.html_text, str)
    assert_type(decode_update(b"{}").message, Message | None)
