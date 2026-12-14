from __future__ import annotations

import html
import math
import re
from abc import ABC, abstractmethod
from datetime import date, datetime, time
from typing import TYPE_CHECKING, cast

from aiogram.enums import MessageEntityType
from aiogram.utils.link import create_tg_link

if TYPE_CHECKING:
    from collections.abc import Generator
    from re import Pattern

    from aiogram.types import MessageEntity

__all__ = (
    "HtmlDecoration",
    "MarkdownDecoration",
    "TextDecoration",
    "add_surrogates",
    "html_decoration",
    "markdown_decoration",
    "remove_surrogates",
)


_UNCHANGED_ENTITIES = frozenset(
    {
        MessageEntityType.BOT_COMMAND,
        MessageEntityType.URL,
        MessageEntityType.MENTION,
        MessageEntityType.PHONE_NUMBER,
        MessageEntityType.HASHTAG,
        MessageEntityType.CASHTAG,
        MessageEntityType.EMAIL,
        MessageEntityType.BANK_CARD_NUMBER,
        MessageEntityType.TON_ADDRESS,
    },
)
_SIMPLE_ENTITIES = frozenset(
    {
        MessageEntityType.BOLD,
        MessageEntityType.ITALIC,
        MessageEntityType.CODE,
        MessageEntityType.UNDERLINE,
        MessageEntityType.STRIKETHROUGH,
        MessageEntityType.SPOILER,
        MessageEntityType.BLOCKQUOTE,
        MessageEntityType.EXPANDABLE_BLOCKQUOTE,
    },
)


def add_surrogates(text: str) -> bytes:
    return text.encode("utf-16-le")


def remove_surrogates(text: bytes) -> str:
    return text.decode("utf-16-le")


class TextDecoration(ABC):
    def apply_entity(self, entity: MessageEntity, text: str) -> str:
        """
        Apply single entity to text

        :param entity:
        :param text:
        :return:
        """
        if entity.type in _UNCHANGED_ENTITIES:
            # These entities should not be changed
            return text
        if entity.type in _SIMPLE_ENTITIES:
            return cast(str, getattr(self, entity.type)(value=text))
        if entity.type == MessageEntityType.PRE:
            return (
                self.pre_language(value=text, language=entity.language)
                if entity.language
                else self.pre(value=text)
            )
        if entity.type == MessageEntityType.TEXT_MENTION:
            from aiogram.types import User

            user = cast(User, entity.user)
            return self.link(value=text, link=f"tg://user?id={user.id}")
        if entity.type == MessageEntityType.TEXT_LINK:
            return self.link(value=text, link=cast(str, entity.url))
        if entity.type == MessageEntityType.CUSTOM_EMOJI:
            return self.custom_emoji(value=text, custom_emoji_id=cast(str, entity.custom_emoji_id))
        if entity.type == MessageEntityType.DATE_TIME:
            return self.date_time(
                value=text,
                unix_time=cast(int, entity.unix_time),
                date_time_format=entity.date_time_format,
            )

        # This case is not possible because of `if` above, but if any new entity is added to
        # API it will be here too
        return self.quote(text)

    def unparse(self, text: str, entities: list[MessageEntity] | None = None) -> str:
        """
        Unparse message entities

        :param text: raw text
        :param entities: Array of MessageEntities
        :return:
        """
        return "".join(
            self._unparse_entities(
                add_surrogates(text),
                sorted(entities, key=lambda item: item.offset) if entities else [],
            ),
        )

    def _unparse_entities(
        self,
        text: bytes,
        entities: list[MessageEntity],
        offset: int | None = None,
        length: int | None = None,
    ) -> Generator[str, None, None]:
        # One pass over ``entities`` (sorted by offset) with an explicit stack of open
        # entities. Offsets are in bytes of the UTF-16-LE ``text``, two per code unit.
        # An entity's children are the entities after it that start before it ends,
        # limited by the parent's own children bound. The output matches the former
        # recursive implementation byte for byte, overlapping entities included.
        pos = offset or 0
        end = length or len(text)
        bound: float = math.inf
        parts: list[str] = []
        stack: list[tuple[MessageEntity, list[str], float, int, int]] = []
        index, count = 0, len(entities)
        while True:
            while index < count:
                entity = entities[index]
                start = entity.offset * 2
                if start >= bound:
                    break
                index += 1
                if start < pos:
                    continue
                if start > pos:
                    parts.append(self.quote(remove_surrogates(text[pos:start])))
                stop = start + entity.length * 2
                stack.append((entity, parts, bound, end, stop))
                parts = []
                pos, end, bound = start, stop or len(text), min(bound, stop)
            if pos < end:
                parts.append(self.quote(remove_surrogates(text[pos:end])))
            if not stack:
                break
            entity, parent, bound, end, pos = stack.pop()
            parent.append(self.apply_entity(entity, "".join(parts)))
            parts = parent
        yield from parts

    @abstractmethod
    def link(self, value: str, link: str) -> str:
        pass

    @abstractmethod
    def bold(self, value: str) -> str:
        pass

    @abstractmethod
    def italic(self, value: str) -> str:
        pass

    @abstractmethod
    def code(self, value: str) -> str:
        pass

    @abstractmethod
    def pre(self, value: str) -> str:
        pass

    @abstractmethod
    def pre_language(self, value: str, language: str) -> str:
        pass

    @abstractmethod
    def underline(self, value: str) -> str:
        pass

    @abstractmethod
    def strikethrough(self, value: str) -> str:
        pass

    @abstractmethod
    def spoiler(self, value: str) -> str:
        pass

    @abstractmethod
    def quote(self, value: str) -> str:
        pass

    @abstractmethod
    def custom_emoji(self, value: str, custom_emoji_id: str) -> str:
        pass

    @abstractmethod
    def blockquote(self, value: str) -> str:
        pass

    @abstractmethod
    def expandable_blockquote(self, value: str) -> str:
        pass

    @abstractmethod
    def date_time(
        self,
        value: str,
        unix_time: int | datetime,
        date_time_format: str | None = None,
    ) -> str:
        pass


class HtmlDecoration(TextDecoration):
    BOLD_TAG = "b"
    ITALIC_TAG = "i"
    UNDERLINE_TAG = "u"
    STRIKETHROUGH_TAG = "s"
    CODE_TAG = "code"
    PRE_TAG = "pre"
    LINK_TAG = "a"
    SPOILER_TAG = "tg-spoiler"
    EMOJI_TAG = "tg-emoji"
    DATE_TIME_TAG = "tg-time"
    BLOCKQUOTE_TAG = "blockquote"

    def _tag(
        self,
        tag: str,
        content: str,
        *,
        attrs: dict[str, str] | None = None,
        flags: list[str] | None = None,
    ) -> str:
        prepared_attrs: list[str] = []
        if attrs:
            # Telegram decodes &amp; &quot; &lt; &gt; and numeric entities in attribute values
            prepared_attrs.extend(f'{k}="{html.escape(str(v))}"' for k, v in attrs.items())
        if flags:
            prepared_attrs.extend(f"{flag}" for flag in flags)

        attrs_str = " ".join(prepared_attrs)
        if attrs_str:
            attrs_str = " " + attrs_str

        return f"<{tag}{attrs_str}>{content}</{tag}>"

    def link(self, value: str, link: str) -> str:
        return self._tag(self.LINK_TAG, value, attrs={"href": link})

    def bold(self, value: str) -> str:
        return self._tag(self.BOLD_TAG, value)

    def italic(self, value: str) -> str:
        return self._tag(self.ITALIC_TAG, value)

    def code(self, value: str) -> str:
        return self._tag(self.CODE_TAG, value)

    def pre(self, value: str) -> str:
        return self._tag(self.PRE_TAG, value)

    def pre_language(self, value: str, language: str) -> str:
        return self._tag(
            self.PRE_TAG,
            self._tag(self.CODE_TAG, value, attrs={"class": f"language-{language}"}),
        )

    def underline(self, value: str) -> str:
        return self._tag(self.UNDERLINE_TAG, value)

    def strikethrough(self, value: str) -> str:
        return self._tag(self.STRIKETHROUGH_TAG, value)

    def spoiler(self, value: str) -> str:
        return self._tag(self.SPOILER_TAG, value)

    def quote(self, value: str) -> str:
        return html.escape(value, quote=False)

    def custom_emoji(self, value: str, custom_emoji_id: str) -> str:
        return self._tag(self.EMOJI_TAG, value, attrs={"emoji-id": custom_emoji_id})

    def blockquote(self, value: str) -> str:
        return self._tag(self.BLOCKQUOTE_TAG, value)

    def expandable_blockquote(self, value: str) -> str:
        return self._tag(self.BLOCKQUOTE_TAG, value, flags=["expandable"])

    def date_time(
        self,
        value: str,
        unix_time: int | datetime,
        date_time_format: str | None = None,
    ) -> str:
        if isinstance(unix_time, datetime):
            unix_time = int(unix_time.timestamp())

        args = {"unix": str(unix_time)}
        if date_time_format:
            args["format"] = date_time_format

        return self._tag(self.DATE_TIME_TAG, value, attrs=args)


class MarkdownDecoration(TextDecoration):
    MARKDOWN_QUOTE_PATTERN: Pattern[str] = re.compile(r"([_*\[\]()~`>#+\-=|{}.!\\])")

    def link(self, value: str, link: str) -> str:
        # Inside (...) of an inline link only "\" and ")" have to be escaped
        link = link.replace("\\", "\\\\").replace(")", "\\)")
        return f"[{value}]({link})"

    def bold(self, value: str) -> str:
        return f"*{value}*"

    def italic(self, value: str) -> str:
        return f"_\r{value}_\r"

    def code(self, value: str) -> str:
        return f"`{value}`"

    def pre(self, value: str) -> str:
        return f"```\n{value}\n```"

    def pre_language(self, value: str, language: str) -> str:
        if re.search(r"[\s\x00`]", language):
            # The language ends at the first whitespace or "`" and can't be escaped
            return self.pre(value=value)
        return f"```{language}\n{value}\n```"

    def underline(self, value: str) -> str:
        return f"__\r{value}__\r"

    def strikethrough(self, value: str) -> str:
        return f"~{value}~"

    def spoiler(self, value: str) -> str:
        return f"||{value}||"

    def quote(self, value: str) -> str:
        return re.sub(pattern=self.MARKDOWN_QUOTE_PATTERN, repl=r"\\\1", string=value)

    def custom_emoji(self, value: str, custom_emoji_id: str) -> str:
        link = create_tg_link("emoji", id=custom_emoji_id)
        return f"!{self.link(value=value, link=link)}"

    @staticmethod
    def _quote_lines(value: str) -> tuple[str, str]:
        # Split on "\n" only: "\r" is the italic/underline separator, and a trailing
        # newline belongs after the quote, not inside it as an empty quoted line.
        body, newline = (value[:-1], "\n") if value.endswith("\n") else (value, "")
        if not body:
            return "", newline
        return "\n".join(f">{line}" for line in body.split("\n")), newline

    def blockquote(self, value: str) -> str:
        quoted, newline = self._quote_lines(value)
        return quoted + newline

    def expandable_blockquote(self, value: str) -> str:
        quoted, newline = self._quote_lines(value)
        # "**" on the first line is the expandability mark
        return ("**" if quoted else "") + quoted + "||" + newline

    def date_time(
        self,
        value: str,
        unix_time: int | datetime,
        date_time_format: str | None = None,
    ) -> str:
        if isinstance(unix_time, datetime):
            unix_time = int(unix_time.timestamp())

        link_params = {"unix": str(unix_time)}
        if date_time_format:
            link_params["format"] = date_time_format
        link = create_tg_link("time", **link_params)

        return f"!{self.link(value, link=link)}"


html_decoration = HtmlDecoration()
markdown_decoration = MarkdownDecoration()
