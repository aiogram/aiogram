from aiogram.dispatcher.middlewares.manager import MiddlewareManager


class TestMiddlewareManager:
    async def test_register(self):
        manager = MiddlewareManager()

        @manager
        async def middleware(ctx):
            await ctx.next()

        assert middleware in manager
        manager.unregister(middleware)
        assert middleware not in manager
