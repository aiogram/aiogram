from __future__ import annotations

import weakref
from collections.abc import Generator, Iterable, Mapping
from typing import TYPE_CHECKING, Any, Final

from aiogram.filters.execution import SyncFilterMode

from .di import Binder
from .event.bases import UNHANDLED
from .event.event import EventObserver
from .event.telegram import TelegramEventObserver
from .flags import normalize_flags
from .snapshot import EpochDict, EpochList, touch
from .table import check_graph, compile_plan, enter_frame

if TYPE_CHECKING:
    from aiogram.types import TelegramObject

INTERNAL_UPDATE_TYPES: Final[frozenset[str]] = frozenset({"update", "error"})


class Router:
    """
    Router can route update, and it nested update types like messages, callback query,
    polls and all other event types.

    Event handlers can be registered in observer by two ways:

    - By observer method - :obj:`router.<event_type>.register(handler, <filters, ...>)`
    - By decorator - :obj:`@router.<event_type>(<filters, ...>)`
    """

    def __init__(
        self, *, name: str | None = None, flags: Mapping[str, Any] | Iterable[Any] | None = None
    ) -> None:
        """
        :param name: Optional router name, can be useful for debugging
        :param flags: Flags (a mapping, or flag spec instances) inherited by the handlers of this
            router and of the routers included in it, per path: an inner router's and the
            handler's own flags win
        """

        self.name = name or hex(id(self))
        self._flags: EpochDict[str, Any] = EpochDict(self, normalize_flags(flags))

        # Weak: a parent owns its children, so a router never keeps a retired dispatcher alive
        self._parent_routers: tuple[weakref.ref[Router], ...] = ()
        self._sub_routers: list[Router] = EpochList(self)

        # Observers
        self.message = TelegramEventObserver(router=self, event_name="message")
        self.edited_message = TelegramEventObserver(router=self, event_name="edited_message")
        self.channel_post = TelegramEventObserver(router=self, event_name="channel_post")
        self.edited_channel_post = TelegramEventObserver(
            router=self,
            event_name="edited_channel_post",
        )
        self.inline_query = TelegramEventObserver(router=self, event_name="inline_query")
        self.chosen_inline_result = TelegramEventObserver(
            router=self,
            event_name="chosen_inline_result",
        )
        self.callback_query = TelegramEventObserver(router=self, event_name="callback_query")
        self.shipping_query = TelegramEventObserver(router=self, event_name="shipping_query")
        self.pre_checkout_query = TelegramEventObserver(
            router=self,
            event_name="pre_checkout_query",
        )
        self.poll = TelegramEventObserver(router=self, event_name="poll")
        self.poll_answer = TelegramEventObserver(router=self, event_name="poll_answer")
        self.my_chat_member = TelegramEventObserver(router=self, event_name="my_chat_member")
        self.chat_member = TelegramEventObserver(router=self, event_name="chat_member")
        self.chat_join_request = TelegramEventObserver(router=self, event_name="chat_join_request")
        self.message_reaction = TelegramEventObserver(router=self, event_name="message_reaction")
        self.message_reaction_count = TelegramEventObserver(
            router=self,
            event_name="message_reaction_count",
        )
        self.chat_boost = TelegramEventObserver(router=self, event_name="chat_boost")
        self.removed_chat_boost = TelegramEventObserver(
            router=self,
            event_name="removed_chat_boost",
        )
        self.deleted_business_messages = TelegramEventObserver(
            router=self,
            event_name="deleted_business_messages",
        )
        self.business_connection = TelegramEventObserver(
            router=self,
            event_name="business_connection",
        )
        self.edited_business_message = TelegramEventObserver(
            router=self,
            event_name="edited_business_message",
        )
        self.business_message = TelegramEventObserver(router=self, event_name="business_message")
        self.purchased_paid_media = TelegramEventObserver(
            router=self,
            event_name="purchased_paid_media",
        )
        self.managed_bot = TelegramEventObserver(router=self, event_name="managed_bot")
        self.guest_message = TelegramEventObserver(router=self, event_name="guest_message")
        self.subscription = TelegramEventObserver(router=self, event_name="subscription")
        self.stopped_message_generation = TelegramEventObserver(
            router=self,
            event_name="stopped_message_generation",
        )
        self.widget_query = TelegramEventObserver(router=self, event_name="widget_query")
        self.shared_widget_query = TelegramEventObserver(
            router=self,
            event_name="shared_widget_query",
        )

        self.errors = self.error = TelegramEventObserver(router=self, event_name="error")

        self.startup = EventObserver()
        self.shutdown = EventObserver()

        self.observers: dict[str, TelegramEventObserver] = {
            "message": self.message,
            "edited_message": self.edited_message,
            "channel_post": self.channel_post,
            "edited_channel_post": self.edited_channel_post,
            "inline_query": self.inline_query,
            "chosen_inline_result": self.chosen_inline_result,
            "callback_query": self.callback_query,
            "shipping_query": self.shipping_query,
            "pre_checkout_query": self.pre_checkout_query,
            "poll": self.poll,
            "poll_answer": self.poll_answer,
            "my_chat_member": self.my_chat_member,
            "chat_member": self.chat_member,
            "chat_join_request": self.chat_join_request,
            "message_reaction": self.message_reaction,
            "message_reaction_count": self.message_reaction_count,
            "chat_boost": self.chat_boost,
            "removed_chat_boost": self.removed_chat_boost,
            "deleted_business_messages": self.deleted_business_messages,
            "business_connection": self.business_connection,
            "edited_business_message": self.edited_business_message,
            "business_message": self.business_message,
            "purchased_paid_media": self.purchased_paid_media,
            "managed_bot": self.managed_bot,
            "guest_message": self.guest_message,
            "subscription": self.subscription,
            "stopped_message_generation": self.stopped_message_generation,
            "widget_query": self.widget_query,
            "shared_widget_query": self.shared_widget_query,
            "error": self.errors,
        }

    @property
    def sub_routers(self) -> list[Router]:
        """Included routers, in inclusion order (use :meth:`include_router` to add one)."""
        return self._sub_routers

    @sub_routers.setter
    def sub_routers(self, value: Iterable[Router]) -> None:
        self._sub_routers = EpochList(self, value)
        touch(self)

    @property
    def flags(self) -> dict[str, Any]:
        """Flags the handlers of this router and of its sub-routers inherit (see ``__init__``)."""
        return self._flags

    @flags.setter
    def flags(self, value: Mapping[str, Any] | Iterable[Any] | None) -> None:
        self._flags = EpochDict(self, normalize_flags(value))
        touch(self)

    def __str__(self) -> str:
        return f"{type(self).__name__} {self.name!r}"

    def __repr__(self) -> str:
        return f"<{self}>"

    def resolve_used_update_types(self, skip_events: set[str] | None = None) -> list[str]:
        """
        Resolve registered event names

        Is useful for getting updates only for registered event types.

        :param skip_events: skip specified event names
        :return: sorted list of registered names
        """
        handlers_in_use: set[str] = set()
        if skip_events is None:
            skip_events = set()
        skip_events = {*skip_events, *INTERNAL_UPDATE_TYPES}

        for router in self.chain_tail:
            for update_name, observer in router.observers.items():
                if observer.handlers and update_name not in skip_events:
                    handlers_in_use.add(update_name)

        return sorted(handlers_in_use)

    async def propagate_event(self, update_type: str, event: TelegramObject, **kwargs: Any) -> Any:
        """
        Route ``event`` through this router and its sub-routers, compiling the plan on each call.

        The dispatcher's own path uses a precompiled table (:mod:`aiogram.dispatcher.table`).
        Handlers inherit the inner middlewares and flags of this router's parents, so this raises
        on a router with several parents (:attr:`parent_router`).
        """
        check_graph(self)
        root = self
        for root in self.chain_head:  # noqa: B007 - the last one is the root
            pass
        plan = compile_plan(
            self,
            update_type,
            on_handler_result=getattr(root, "_on_handler_result", None),
            sync_filters=getattr(root, "sync_filters", SyncFilterMode.INLINE),
            binder=Binder(resolvers)
            if (resolvers := getattr(root, "param_resolvers", ()))
            else None,
        )
        if plan is None:
            return UNHANDLED
        return await enter_frame(plan.frames[0], event, kwargs)

    @property
    def chain_head(self) -> Generator[Router, None, None]:
        router: Router | None = self
        while router:
            yield router
            router = router.parent_router

    @property
    def chain_tail(self) -> Generator[Router, None, None]:
        yield self
        for router in self.sub_routers:
            yield from router.chain_tail

    @property
    def parent_routers(self) -> tuple[Router, ...]:
        """The routers this router is included in, in inclusion order."""
        return tuple(parent for ref in self._parent_routers if (parent := ref()) is not None)

    @property
    def parent_router(self) -> Router | None:
        """
        The single parent router, or ``None``.

        A router included in several routers has no single parent: this raises then, use
        :attr:`parent_routers`.
        """
        parents = self.parent_routers
        if len(parents) > 1:
            names = ", ".join(repr(parent) for parent in parents)
            msg = f"{self!r} has several parent routers ({names}), use parent_routers"
            raise RuntimeError(msg)
        return parents[0] if parents else None

    @parent_router.setter
    def parent_router(self, router: Router) -> None:
        """
        Add ``router`` as a parent of this router (what :meth:`include_router` does).

        Self- and circular- referencing and including the same router twice in one parent are not
        allowed here.

        :param router:
        """
        if not isinstance(router, Router):
            msg = f"router should be instance of Router not {type(router).__name__!r}"
            raise ValueError(msg)
        parents = self.parent_routers
        if router in parents:
            msg = f"Router is already attached to {router!r}"
            raise RuntimeError(msg)
        if self == router:
            msg = "Self-referencing routers is not allowed"
            raise RuntimeError(msg)
        if any(item is router for item in self.chain_tail):
            msg = "Circular referencing of Router is not allowed"
            raise RuntimeError(msg)

        self._parent_routers = (*map(weakref.ref, parents), weakref.ref(router))
        router.sub_routers.append(self)

    def include_routers(self, *routers: Router) -> None:
        """
        Attach multiple routers.

        :param routers:
        :return:
        """
        if not routers:
            msg = "At least one router must be provided"
            raise ValueError(msg)
        for router in routers:
            self.include_router(router)

    def include_router(self, router: Router) -> Router:
        """
        Attach another router.

        :param router:
        :return:
        """
        if not isinstance(router, Router):
            msg = f"router should be instance of Router not {type(router).__name__!r}"
            raise ValueError(msg)
        router.parent_router = self
        return router

    async def emit_startup(self, *args: Any, **kwargs: Any) -> None:
        """
        Recursively call startup callbacks

        :param args:
        :param kwargs:
        :return:
        """
        kwargs.update(router=self)
        await self.startup.trigger(*args, **kwargs)
        for router in self.sub_routers:
            await router.emit_startup(*args, **kwargs)

    async def emit_shutdown(self, *args: Any, **kwargs: Any) -> None:
        """
        Recursively call shutdown callbacks to graceful shutdown

        :param args:
        :param kwargs:
        :return:
        """
        kwargs.update(router=self)
        await self.shutdown.trigger(*args, **kwargs)
        for router in self.sub_routers:
            await router.emit_shutdown(*args, **kwargs)
