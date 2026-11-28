"""
Types and methods build their schema on first use, not at ``import aiogram``.

Each check runs in a fresh interpreter: this test process imports :mod:`aiogram.test`,
which builds every schema up front, so nothing here would still be unbuilt.
"""

import subprocess
import sys
import textwrap


def run_fresh(code: str) -> str:
    result = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_import_builds_no_schema():
    out = run_fresh(
        """
        from aiogram import methods, types

        for module in (types, methods):
            for name in module.__all__:
                obj = getattr(module, name)
                # Request and Response are plain models, built at import with ResponseParameters;
                # the abstract TelegramMethod is built as the origin of TelegramMethod[...]
                built = {"Request", "Response", "ResponseParameters", "TelegramMethod"}
                if hasattr(obj, "model_rebuild") and name not in built:
                    if obj.__pydantic_complete__:
                        print(name)
        """
    )
    assert out == ""


def test_every_type_and_method_builds_on_first_use():
    out = run_fresh(
        """
        from aiogram import methods, types

        def first_use(model):
            model.__pydantic_validator__.validate_python  # raises if not fully defined

        names = 0
        for module in (types, methods):
            for name in module.__all__:
                obj = getattr(module, name)
                if hasattr(obj, "model_rebuild"):
                    first_use(obj)
                    assert obj.__pydantic_complete__, name
                    names += 1
        print(names)
        """
    )
    assert int(out) > 600  # every model of both packages, about 430 types and 200 methods


def test_never_built_type_nested_in_other_contexts():
    run_fresh(
        """
        from pydantic import BaseModel, TypeAdapter

        from aiogram.types import CallbackQuery, Chat, Message

        chat = {"id": 1, "type": "private"}
        message = {"message_id": 1, "date": 1, "chat": chat, "reply_to_message": {
            "message_id": 2, "date": 1, "chat": chat,
        }}

        class Box(BaseModel):
            message: Message

        assert Box.model_validate({"message": message}).message.reply_to_message.chat.id == 1
        assert TypeAdapter(list[Chat]).validate_python([chat])[0].id == 1

        class MyQuery(CallbackQuery):
            pass

        query = {"id": "1", "chat_instance": "1", "from": {
            "id": 1, "is_bot": False, "first_name": "a",
        }, "message": message}
        assert MyQuery.model_validate(query).message.chat.id == 1
        """
    )


def test_first_use_ignores_the_callers_names():
    # A caller that defines its own ``Chat`` or ``User`` must not change what the type refers to.
    for build in ("Message.model_validate(message)", "Box.model_validate({'m': message}).m"):
        run_fresh(
            f"""
            from pydantic import BaseModel

            from aiogram.types import Message

            class Chat(BaseModel):
                app_id: int

            class User(BaseModel):
                db_id: int

            class Box(BaseModel):
                m: Message

            message = {{"message_id": 1, "date": 1, "chat": {{"id": 1, "type": "private"}}, "from": {{
                "id": 1, "is_bot": False, "first_name": "a",
            }}}}
            assert {build}.chat.id == 1
            """
        )


def test_first_use_inside_a_function_ignores_its_locals():
    run_fresh(
        """
        from pydantic import BaseModel

        from aiogram.types import Chat, Message

        message = {"message_id": 1, "date": 1, "chat": {"id": 1, "type": "private"}}

        def nested():
            Chat = dict  # noqa: F841

            class Box(BaseModel):
                m: Message

            return Box.model_validate({"m": message}).m

        def direct():
            Chat = dict  # noqa: F841
            return Message.model_validate(message)

        assert type(nested().chat) is Chat
        assert type(direct().chat) is Chat
        """
    )


def test_first_use_from_module_level():
    out = run_fresh(
        """
        from aiogram.methods import GetMe
        from aiogram.types import Chat

        print(Chat.__pydantic_validator__.validate_python({"id": 1, "type": "private"}).id)
        print(GetMe.__pydantic_validator__.validate_python({}).__api_method__)
        """
    )
    assert out.split() == ["1", "getMe"]


def test_user_model_hierarchy_with_forward_reference():
    run_fresh(
        """
        from aiogram.types import TelegramObject

        class Parent(TelegramObject):
            child: "Child | None" = None

        class Child(Parent):
            pass

        assert Parent(child=Child()).child == Child()
        """
    )


def test_concurrent_first_use():
    run_fresh(
        """
        import threading

        from aiogram.types import Update

        data = {"update_id": 1, "message": {
            "message_id": 1, "date": 1, "chat": {"id": 1, "type": "private"}, "text": "hi",
        }}
        barrier = threading.Barrier(8)
        results, errors = [], []

        def validate():
            barrier.wait()
            try:
                results.append(Update.model_validate(data))
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=validate) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert not errors, errors
        assert len(results) == 8
        assert all(result == results[0] for result in results)
        """
    )


def test_never_used_type_copy_dump_pickle():
    run_fresh(
        """
        import pickle

        from aiogram.types import Chat, Message

        # model_construct skips validation: the serializer is the first use here
        chat = Chat.model_construct(id=1, type="private")
        assert chat.model_dump(exclude_none=True) == {"id": 1, "type": "private"}
        assert chat.model_copy(update={"id": 2}).id == 2
        assert pickle.loads(pickle.dumps(chat)) == chat

        message = Message.model_validate({"message_id": 1, "date": 1, "chat": {"id": 1, "type": "private"}})
        assert pickle.loads(pickle.dumps(message)) == message
        assert Message.model_validate_json(message.model_dump_json()) == message
        """
    )


def test_user_bot_and_method_subclasses():
    run_fresh(
        """
        import asyncio
        import json

        from aiogram import Bot
        from aiogram.client.session.base import BaseSession
        from aiogram.methods import TelegramMethod
        from aiogram.types import User

        class GetBotUser(TelegramMethod[User]):
            __returning__ = User
            __api_method__ = "getBotUser"

            full: bool | None = None

        class Session(BaseSession):
            async def make_request(self, bot, method, timeout=None):
                assert method.model_dump(exclude_none=True) == {"full": True}
                user = {"id": 1, "is_bot": True, "first_name": "b"}
                content = json.dumps({"ok": True, "result": user})
                return self.check_response(bot, method, 200, content).result

            async def stream_content(self, *args, **kwargs):
                yield b""

            async def close(self):
                pass

        class MyBot(Bot):
            pass

        async def main():
            bot = MyBot(token="42:" + "A" * 35, session=Session())
            user = await bot(GetBotUser(full=True))
            assert type(user) is User and user.id == 1

        asyncio.run(main())
        """
    )


def test_user_subclass_does_not_leak_names_into_nested_types():
    run_fresh(
        """
        from pydantic import BaseModel

        from aiogram.types import Update
        from aiogram.types import User as TelegramUser

        class User(BaseModel):
            db_id: int

        class MyUpdate(Update):
            pass

        update = MyUpdate.model_validate({"update_id": 1, "callback_query": {
            "id": "1", "chat_instance": "c", "from": {"id": 1, "is_bot": False, "first_name": "a"},
        }})
        assert type(update.callback_query.from_user) is TelegramUser
        """
    )


def test_rebuild_of_models_outside_aiogram_modules():
    from pydantic import create_model

    from aiogram.types import TelegramObject

    class Local(TelegramObject):
        value: int

    assert Local.model_rebuild(force=True, _parent_namespace_depth=0) is True
    # an aiogram-named model whose module is not imported resolves like a user model
    orphan = create_model(
        "Orphan", __base__=TelegramObject, __module__="aiogram.not_imported", x=(int, 1)
    )
    assert orphan.model_validate({}).x == 1
