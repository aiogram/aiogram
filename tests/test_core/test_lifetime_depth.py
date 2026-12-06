"""B-11: the depth bound seen from Python (13 B7, B-14).

The decoder rejects nesting deeper than 128 objects (``decode/error.rs``), so no decoded tree is
deeper than that; the Rust tests in ``decode/tests/depth.rs`` drop the deepest tree on a small
stack. Here: 128 levels decode, 129 give an update whose ``decode_error`` is a depth
``UpdateDecodeError``, and a 10 000-level input fails the same way instead of overflowing the stack,
on every interpreter.
"""

from __future__ import annotations

from aiogram import _core

decode_update = _core.decode.decode_update
UpdateDecodeError = _core.decode.UpdateDecodeError

MAX_DEPTH = 128
HEAD = '{"message_id":1,"date":1,"chat":{"id":1,"type":"private"}'


def update(depth: int) -> bytes:
    """An update whose deepest object (the innermost ``chat``) is at ``depth``: the update, then
    ``depth - 2`` messages, each the ``reply_to_message`` of the one before."""
    messages = depth - 2
    body = ',"reply_to_message":'.join([HEAD] * messages) + "}" * messages
    return f'{{"update_id":1,"message":{body}}}'.encode()


def depth_of(view) -> int:
    depth, message = 2, view.message  # the update and its message
    while message.reply_to_message is not None:
        depth, message = depth + 1, message.reply_to_message
    return depth + 1  # the innermost chat


def depth_error(depth: int) -> UpdateDecodeError:
    error = decode_update(update(depth)).decode_error
    assert isinstance(error, UpdateDecodeError)
    assert "nesting deeper than 128 objects" in str(error)
    # the first object past the bound: the chat of the 127th message (the update is level 1)
    assert error.path == "message" + ".reply_to_message" * (MAX_DEPTH - 2) + ".chat"
    return error


def test_depth_128_decodes_and_129_fails():
    deepest = decode_update(update(MAX_DEPTH))
    assert deepest.decode_error is None
    assert depth_of(deepest) == MAX_DEPTH
    depth_error(MAX_DEPTH + 1)


def test_ten_thousand_levels_fail_cleanly():
    depth_error(10_000)
