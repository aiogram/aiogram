from aiogram.methods import EditMessageText
from aiogram.types import SentGuestMessage


class TestSentGuestMessage:
    def test_edit_text(self):
        sent = SentGuestMessage(inline_message_id="abc")
        method = sent.edit_text("new text")

        assert isinstance(method, EditMessageText)
        assert method.inline_message_id == "abc"
        assert method.text == "new text"
        assert method.chat_id is None
        assert method.message_id is None
