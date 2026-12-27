import inspect

import pytest

from aiogram.filters.callback_data import CallbackData
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    WebAppInfo,
)
from aiogram.utils.keyboard import (
    InlineKeyboardBuilder,
    KeyboardBuilder,
    ReplyKeyboardBuilder,
)


class MyCallback(CallbackData, prefix="test"):
    value: str


class TestKeyboardBuilder:
    def test_init(self):
        with pytest.raises(ValueError):
            KeyboardBuilder(button_type=object)

    def test_init_success(self):
        builder = KeyboardBuilder(button_type=KeyboardButton)
        assert builder._button_type is KeyboardButton
        builder = InlineKeyboardBuilder()
        assert builder._button_type is InlineKeyboardButton
        builder = ReplyKeyboardBuilder()
        assert builder._button_type is KeyboardButton

    def test_validate_button(self):
        builder = InlineKeyboardBuilder()
        with pytest.raises(ValueError):
            builder._validate_button(button=object())
        with pytest.raises(ValueError):
            builder._validate_button(button=KeyboardButton(text="test"))
        assert builder._validate_button(
            button=InlineKeyboardButton(text="test", callback_data="callback")
        )

    def test_validate_buttons(self):
        builder = InlineKeyboardBuilder()
        with pytest.raises(ValueError):
            builder._validate_buttons(object(), object())
        with pytest.raises(ValueError):
            builder._validate_buttons(KeyboardButton(text="test"))
        with pytest.raises(ValueError):
            builder._validate_buttons(
                InlineKeyboardButton(text="test", callback_data="callback"),
                KeyboardButton(text="test"),
            )
        assert builder._validate_button(
            InlineKeyboardButton(text="test", callback_data="callback")
        )

    def test_validate_row(self):
        builder = ReplyKeyboardBuilder()

        with pytest.raises(ValueError):
            assert builder._validate_row(
                row=(
                    KeyboardButton(text=f"test {index}") for index in range(builder.max_width + 5)
                )
            )

        with pytest.raises(ValueError):
            assert builder._validate_row(
                row=[
                    KeyboardButton(text=f"test {index}") for index in range(builder.max_width + 5)
                ]
            )

        for count in range(11):
            assert builder._validate_row(
                row=[KeyboardButton(text=f"test {index}") for index in range(count)]
            )

    def test_validate_markup_invalid_type(self):
        builder = ReplyKeyboardBuilder()
        with pytest.raises(ValueError):
            builder._validate_markup(markup=())

    def test_validate_markup_too_many_buttons(self):
        builder = ReplyKeyboardBuilder()
        with pytest.raises(ValueError):
            builder._validate_markup(
                markup=[
                    [KeyboardButton(text=f"{row}.{col}") for col in range(builder.max_width)]
                    for row in range(builder.max_buttons)
                ]
            )

    def test_add_too_many_buttons(self):
        builder = InlineKeyboardBuilder()
        buttons = [
            InlineKeyboardButton(text=f"{index}", callback_data=f"{index}")
            for index in range(builder.max_buttons)
        ]
        builder.add(*buttons)
        with pytest.raises(ValueError, match="Too much buttons"):
            builder.add(InlineKeyboardButton(text="extra", callback_data="extra"))
        # The failed add must not change the builder
        assert sum(len(row) for row in builder.export()) == builder.max_buttons

    def test_row_too_many_buttons(self):
        builder = InlineKeyboardBuilder()
        buttons = [
            InlineKeyboardButton(text=f"{index}", callback_data=f"{index}")
            for index in range(builder.max_buttons + 1)
        ]
        with pytest.raises(ValueError, match="Too much buttons"):
            builder.row(*buttons)
        assert builder.export() == []

    def test_attach_too_many_buttons(self):
        builder = InlineKeyboardBuilder()
        builder.add(
            *[
                InlineKeyboardButton(text=f"{index}", callback_data=f"{index}")
                for index in range(60)
            ]
        )
        other = InlineKeyboardBuilder()
        other.add(
            *[
                InlineKeyboardButton(text=f"{index}", callback_data=f"{index}")
                for index in range(41)
            ]
        )
        with pytest.raises(ValueError, match="Too much buttons"):
            builder.attach(other)
        assert sum(len(row) for row in builder.export()) == 60

    def test_validate_size(self):
        builder = ReplyKeyboardBuilder()
        with pytest.raises(ValueError):
            builder._validate_size(None)
        with pytest.raises(ValueError):
            builder._validate_size(2.0)

        with pytest.raises(ValueError):
            builder._validate_size(0)

        with pytest.raises(ValueError):
            builder._validate_size(builder.max_width + 5)
        for size in range(1, 9):
            builder._validate_size(size)

    def test_export(self):
        builder = ReplyKeyboardBuilder(markup=[[KeyboardButton(text="test")]])
        markup = builder.export()
        assert id(builder._markup) != id(markup)

        markup.clear()
        assert len(builder._markup) == 1
        assert len(markup) == 0

    def test_export_isolates_buttons(self):
        original = InlineKeyboardButton(text="a", web_app=WebAppInfo(url="https://a.example"))
        builder = InlineKeyboardBuilder().add(original)

        exported = builder.export()[0][0]
        assert exported is not builder._markup[0][0]
        assert exported.web_app is not builder._markup[0][0].web_app
        exported.text = "changed"
        assert builder.export()[0][0].text == "a"

        builder._markup[0][0].text = "b"
        assert exported.text == "changed"
        assert builder.export()[0][0].text == "b"

    def test_init_does_not_alias_markup(self):
        rows = [[KeyboardButton(text="a")]]
        builder = ReplyKeyboardBuilder(markup=rows)
        builder.add(KeyboardButton(text="b"))
        assert len(rows) == 1
        assert len(rows[0]) == 1

    @pytest.mark.parametrize(
        "prefix,buttons,shape",
        [
            [0, 1, [1]],
            [7, 1, [8]],
            [7, 2, [8, 1]],
            [8, 1, [8, 1]],
            [3, 20, [8, 8, 7]],
            [8, 0, [8]],
        ],
    )
    def test_add_max_width_edges(self, prefix, buttons, shape):
        builder = InlineKeyboardBuilder()
        builder.add(*(InlineKeyboardButton(text=f"p{i}") for i in range(prefix)))
        builder.add(*(InlineKeyboardButton(text=f"b{i}") for i in range(buttons)))
        assert [len(row) for row in builder.export()] == shape

    def test_add_invalid_keeps_markup(self):
        builder = ReplyKeyboardBuilder(markup=[[KeyboardButton(text="a")]])
        with pytest.raises(ValueError):
            builder.add(KeyboardButton(text="b"), InlineKeyboardButton(text="c"))
        assert len(builder._markup) == 1
        assert len(builder._markup[0]) == 1

    @pytest.mark.parametrize(
        "builder,button",
        [
            [
                ReplyKeyboardBuilder(markup=[[KeyboardButton(text="test")]]),
                KeyboardButton(text="test2"),
            ],
            [
                InlineKeyboardBuilder(markup=[[InlineKeyboardButton(text="test")]]),
                InlineKeyboardButton(text="test2"),
            ],
        ],
    )
    def test_copy(self, builder, button):
        builder1 = builder
        builder2 = builder1.copy()
        assert builder1 != builder2

        builder1.add(button)
        builder2.row(button)

        markup1 = builder1.export()
        markup2 = builder2.export()
        assert markup1 != markup2

        assert len(markup1) == 1
        assert len(markup2) == 2
        assert len(markup1[0]) == 2
        assert len(markup2[0]) == 1

    @pytest.mark.parametrize(
        "count,rows,last_columns",
        [
            [0, 0, 0],
            [3, 1, 3],
            [8, 1, 8],
            [12, 2, 2],
            [16, 2, 6],
            [22, 3, 2],
        ],
    )
    def test_add(self, count: int, rows: int, last_columns: int):
        builder = ReplyKeyboardBuilder()

        for index in range(count):
            builder.add(KeyboardButton(text=f"btn-{index}"))
        markup = builder.export()

        assert len(list(builder.buttons)) == count
        assert len(markup) == rows
        if last_columns:
            assert len(markup[-1]) == last_columns

    def test_add_wo_max_width(self):
        builder = KeyboardBuilder(button_type=KeyboardButton)
        builder.max_width = 0
        count = 42

        for index in range(count):
            builder.add(KeyboardButton(text=f"btn-{index}"))

        assert len(list(builder.buttons)) == count

    def test_row(
        self,
    ):
        builder = ReplyKeyboardBuilder(markup=[[KeyboardButton(text="test")]])
        builder.row(*(KeyboardButton(text=f"test-{index}") for index in range(10)), width=3)
        markup = builder.export()
        assert len(markup) == 5

    @pytest.mark.parametrize(
        "count,repeat,sizes,shape",
        [
            [0, False, [], []],
            [0, False, [2], []],
            [1, False, [2], [1]],
            [3, False, [2], [2, 1]],
            [10, False, [3, 2, 1], [3, 2, 1, 1, 1, 1, 1]],
            [12, False, [], [10, 2]],
            [12, True, [3, 2, 1], [3, 2, 1, 3, 2, 1]],
        ],
    )
    def test_adjust(self, count, repeat, sizes, shape):
        builder = ReplyKeyboardBuilder()
        builder.row(*(KeyboardButton(text=f"test-{index}") for index in range(count)))
        builder.adjust(*sizes, repeat=repeat)
        markup = builder.export()

        assert len(markup) == len(shape)
        for row, expected_size in zip(markup, shape, strict=False):
            assert len(row) == expected_size

    @pytest.mark.parametrize(
        "builder_type,kwargs,expected",
        [
            [ReplyKeyboardBuilder, {"text": "test"}, KeyboardButton(text="test")],
            [
                ReplyKeyboardBuilder,
                {"text": "test", "icon_custom_emoji_id": "emoji-id"},
                KeyboardButton(text="test", icon_custom_emoji_id="emoji-id"),
            ],
            [
                ReplyKeyboardBuilder,
                {"text": "test", "style": "success"},
                KeyboardButton(text="test", style="success"),
            ],
            [
                ReplyKeyboardBuilder,
                {"text": "test", "icon_custom_emoji_id": "emoji-id", "style": "success"},
                KeyboardButton(
                    text="test",
                    icon_custom_emoji_id="emoji-id",
                    style="success",
                ),
            ],
            [
                InlineKeyboardBuilder,
                {"text": "test", "callback_data": "callback"},
                InlineKeyboardButton(text="test", callback_data="callback"),
            ],
            [
                InlineKeyboardBuilder,
                {
                    "text": "test",
                    "icon_custom_emoji_id": "emoji-id",
                    "callback_data": "callback",
                },
                InlineKeyboardButton(
                    text="test",
                    icon_custom_emoji_id="emoji-id",
                    callback_data="callback",
                ),
            ],
            [
                InlineKeyboardBuilder,
                {"text": "test", "style": "primary", "callback_data": "callback"},
                InlineKeyboardButton(text="test", style="primary", callback_data="callback"),
            ],
            [
                InlineKeyboardBuilder,
                {
                    "text": "test",
                    "icon_custom_emoji_id": "emoji-id",
                    "style": "primary",
                    "callback_data": "callback",
                },
                InlineKeyboardButton(
                    text="test",
                    icon_custom_emoji_id="emoji-id",
                    style="primary",
                    callback_data="callback",
                ),
            ],
            [
                InlineKeyboardBuilder,
                {"text": "test", "callback_data": MyCallback(value="test")},
                InlineKeyboardButton(text="test", callback_data="test:test"),
            ],
        ],
    )
    def test_button(self, builder_type, kwargs, expected):
        builder = builder_type()
        builder.button(**kwargs)
        markup = builder.export()
        assert markup[0][0] == expected

    @pytest.mark.parametrize(
        "builder,expected",
        [
            [ReplyKeyboardBuilder(), ReplyKeyboardMarkup],
            [InlineKeyboardBuilder(), InlineKeyboardMarkup],
        ],
    )
    def test_as_markup(self, builder, expected):
        assert isinstance(builder.as_markup(), expected)

    def test_as_markup_reply_options(self):
        markup = ReplyKeyboardBuilder().as_markup(
            is_persistent=True,
            resize_keyboard=True,
            one_time_keyboard=True,
            input_field_placeholder="placeholder",
            selective=True,
            force_reply=True,
        )
        assert markup == ReplyKeyboardMarkup(
            keyboard=[],
            is_persistent=True,
            resize_keyboard=True,
            one_time_keyboard=True,
            input_field_placeholder="placeholder",
            selective=True,
            force_reply=True,
        )

    def test_as_markup_inline_options(self):
        markup = InlineKeyboardBuilder().as_markup(force_reply=True)
        assert markup == InlineKeyboardMarkup(inline_keyboard=[], force_reply=True)

    @pytest.mark.parametrize(
        "builder_type,markup_type,buttons_field",
        [
            [ReplyKeyboardBuilder, ReplyKeyboardMarkup, "keyboard"],
            [InlineKeyboardBuilder, InlineKeyboardMarkup, "inline_keyboard"],
        ],
    )
    def test_as_markup_signature_matches_markup_fields(
        self, builder_type, markup_type, buttons_field
    ):
        parameters = inspect.signature(builder_type.as_markup).parameters
        explicit = [
            name
            for name, parameter in parameters.items()
            if parameter.kind is inspect.Parameter.KEYWORD_ONLY
        ]
        expected = [name for name in markup_type.model_fields if name != buttons_field]
        assert explicit == expected

    @pytest.mark.parametrize(
        "builder,button_kwargs,icon_custom_emoji_id,style",
        [
            [
                ReplyKeyboardBuilder(),
                {"text": "test", "icon_custom_emoji_id": "emoji-id", "style": "success"},
                "emoji-id",
                "success",
            ],
            [
                InlineKeyboardBuilder(),
                {
                    "text": "test",
                    "icon_custom_emoji_id": "emoji-id",
                    "style": "primary",
                    "callback_data": "callback",
                },
                "emoji-id",
                "primary",
            ],
        ],
    )
    def test_as_markup_preserves_icon_and_style(
        self,
        builder,
        button_kwargs,
        icon_custom_emoji_id,
        style,
    ):
        builder.button(**button_kwargs)
        markup = builder.as_markup()
        if isinstance(markup, ReplyKeyboardMarkup):
            button = markup.keyboard[0][0]
        else:
            button = markup.inline_keyboard[0][0]

        assert button.icon_custom_emoji_id == icon_custom_emoji_id
        assert button.style == style

    @pytest.mark.parametrize(
        "markup,builder_type",
        [
            [
                ReplyKeyboardMarkup(
                    keyboard=[
                        [KeyboardButton(text="test-1"), KeyboardButton(text="test-2")],
                        [KeyboardButton(text="test-3")],
                    ]
                ),
                ReplyKeyboardBuilder,
            ],
            [
                InlineKeyboardMarkup(
                    inline_keyboard=[
                        [InlineKeyboardButton(text="test-1"), InlineKeyboardButton(text="test-2")],
                        [InlineKeyboardButton(text="test-3")],
                    ]
                ),
                InlineKeyboardBuilder,
            ],
        ],
    )
    def test_from_markup(self, markup, builder_type):
        builder = builder_type.from_markup(markup)
        assert len(builder.export()) == 2
        assert len(list(builder.buttons)) == 3
        assert builder.as_markup() == markup

    def test_from_markup_keeps_inline_options(self):
        markup = InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="a", callback_data="a")]],
            force_reply=True,
        )
        builder = InlineKeyboardBuilder.from_markup(markup)
        assert builder.as_markup() == markup
        assert builder.copy().as_markup() == markup
        assert builder.as_markup(force_reply=False).force_reply is False

    def test_from_markup_keeps_reply_options(self):
        markup = ReplyKeyboardMarkup(
            keyboard=[[KeyboardButton(text="a")]],
            is_persistent=True,
            resize_keyboard=True,
            one_time_keyboard=True,
            input_field_placeholder="placeholder",
            selective=True,
            force_reply=True,
        )
        builder = ReplyKeyboardBuilder.from_markup(markup)
        assert builder.as_markup() == markup
        assert builder.copy().as_markup() == markup

        overridden = builder.as_markup(resize_keyboard=False, input_field_placeholder="other")
        assert overridden.resize_keyboard is False
        assert overridden.input_field_placeholder == "other"
        assert overridden.one_time_keyboard is True

    def test_attach(self):
        builder = ReplyKeyboardBuilder(
            markup=[
                [
                    KeyboardButton(text="test1"),
                    KeyboardButton(text="test2"),
                    KeyboardButton(text="test3"),
                ]
            ]
        )
        builder.adjust(2)
        builder.attach(ReplyKeyboardBuilder(markup=[[KeyboardButton(text="test2")]]))
        markup = builder.export()
        assert len(markup) == 3
        assert len(markup[0]) == 2
        assert len(markup[1]) == 1
        assert len(markup[2]) == 1

    def test_attach_invalid_button_type(self):
        builder = ReplyKeyboardBuilder(
            markup=[
                [
                    KeyboardButton(text="test1"),
                    KeyboardButton(text="test2"),
                    KeyboardButton(text="test3"),
                ]
            ]
        )
        with pytest.raises(ValueError):
            builder.attach(InlineKeyboardBuilder(markup=[[InlineKeyboardButton(text="test2")]]))

    def test_attach_not_builder(self):
        builder = ReplyKeyboardBuilder(
            markup=[
                [
                    KeyboardButton(text="test1"),
                    KeyboardButton(text="test2"),
                    KeyboardButton(text="test3"),
                ]
            ]
        )
        with pytest.raises(ValueError):
            builder.attach(KeyboardButton(text="test2"))
