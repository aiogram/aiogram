from collections.abc import Mapping, Sequence
from contextlib import AbstractAsyncContextManager, nullcontext
from typing import TYPE_CHECKING, Any, TypeVar, cast, overload

from aiogram.fsm.storage.base import (
    BaseStorage,
    IsolationScope,
    StateType,
    StorageKey,
    StorageRecord,
)

if TYPE_CHECKING:
    from aiogram.fsm.data import DataAdapter, DataMode

_T = TypeVar("_T")


class FSMContext:
    def __init__(
        self,
        storage: BaseStorage,
        key: StorageKey,
        adapters: Sequence["DataAdapter"] = (),
        scope: IsolationScope | None = None,
    ) -> None:
        """
        :param storage: FSM storage
        :param key: storage key
        :param adapters: typed-data adapters tried before the built-in ones
            (:code:`FSMData`, stdlib dataclasses)
        :param scope: the isolation scope of the update (set by the FSM middleware)
        """
        self.storage = storage
        self.key = key
        self.adapters = tuple(adapters)
        self.scope = scope

    def release_isolation(self) -> AbstractAsyncContextManager[None]:
        """
        Let other updates of this FSM key run while the block waits, for example for the
        user's reply::

            async with state.release_isolation():
                answer = await wait_for_reply(...)
            current = await state.get_state()  # may have changed meanwhile

        See :meth:`IsolationScope.release_isolation`. A no-op for a context created without
        a scope (:code:`FSMContext(storage, key)`).
        """
        if self.scope is None:
            return nullcontext()
        return self.scope.release_isolation()

    async def set_state(self, state: StateType = None) -> None:
        await self.storage.set_state(key=self.key, state=state)

    async def get_state(self) -> str | None:
        return await self.storage.get_state(key=self.key)

    async def set_data(self, data: Mapping[str, Any] | object) -> None:
        """
        Replace the data: a typed object (:code:`FSMData`, a dataclass, a type an adapter
        supports) as its full dump, anything else (a mapping) as it is.
        """
        adapter = None if type(data) is dict else self._find_adapter(type(data))
        if adapter is None:
            await self.storage.set_data(key=self.key, data=cast(Mapping[str, Any], data))
            return
        if self._raw(adapter, "_raw_writes"):
            raw_storage = cast(Any, self.storage)
            schema = cast(Any, adapter).schema(type(data))
            await raw_storage._set_data_raw(self.key, schema.dump_json(data))
            return
        await self.storage.set_data(key=self.key, data=adapter.dump(data, mode=self._mode))

    @overload
    async def get_data(self) -> dict[str, Any]: ...

    @overload
    async def get_data(self, tp: type[_T]) -> _T: ...

    async def get_data(self, tp: type[Any] | None = None) -> Any:
        """
        The stored data: a dict, or loaded into :code:`tp` (keys it does not declare are
        ignored). Raises :class:`~aiogram.fsm.data.FSMDataError` when the data does not load.
        """
        if tp is None:
            return await self.storage.get_data(key=self.key)
        adapter = self._adapter(tp)
        if self._raw(adapter, "_raw_reads"):
            return await self._load_raw(adapter, tp)
        return self._load(adapter, tp, await self.storage.get_data(key=self.key))

    async def get_record(self) -> StorageRecord:
        """State and data of this context's key (see :meth:`BaseStorage.get_records`)."""
        (record,) = await self.storage.get_records(self.key)
        return record

    @overload
    async def get_value(self, key: str) -> Any | None: ...

    @overload
    async def get_value(self, key: str, default: Any) -> Any: ...

    async def get_value(self, key: str, default: Any | None = None) -> Any | None:
        return await self.storage.get_value(storage_key=self.key, dict_key=key, default=default)

    @overload
    async def update_data(
        self,
        data: Mapping[str, Any] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]: ...

    @overload
    async def update_data(self, data: type[_T], **kwargs: Any) -> _T: ...

    @overload
    async def update_data(self, data: _T, /) -> _T: ...

    async def update_data(self, data: Any = None, **kwargs: Any) -> Any:
        """
        Merge into the stored data, keeping the keys not given.

        - :code:`update_data(mapping, **kwargs)`: a dict merge, returns the merged dict;
        - :code:`update_data(Form, **fields)`: a typed patch, each field checked
          (:code:`ConversionError` for a value, :code:`TypeError` for an unknown name);
        - :code:`update_data(form)`: merges the fields given explicitly to :code:`form`.

        The typed forms return the merged data loaded into the type, and raise
        :class:`~aiogram.fsm.data.FSMDataError` (after the write) when it does not load yet.
        """
        if isinstance(data, type):
            tp: type[Any] = data
            adapter = self._adapter(tp)
            patch = adapter.dump_fields(tp, kwargs, mode=self._mode)
        else:
            found = None if data is None or type(data) is dict else self._find_adapter(type(data))
            if found is None:  # the dict API, as in 3.x
                if data:
                    kwargs.update(data)
                return await self.storage.update_data(key=self.key, data=kwargs)
            if kwargs:
                msg = "update_data(obj) takes no keyword arguments; use replace() on the object"
                raise TypeError(msg)
            tp, adapter = type(data), found
            patch = adapter.dump(data, exclude_unset=True, mode=self._mode)
        merged = await self.storage.update_data(key=self.key, data=patch)
        return self._load(adapter, tp, merged)

    async def clear(self) -> None:
        await self.set_state(state=None)
        await self.set_data({})

    @property
    def _mode(self) -> "DataMode":
        return "python" if self.storage.stores_objects else "json"

    def _find_adapter(self, tp: type) -> "DataAdapter | None":
        # imported on first use: it loads the converter core (aiogram._core)
        from aiogram.fsm.data import _BUILTIN_ADAPTERS

        for adapter in (*self.adapters, *_BUILTIN_ADAPTERS):
            if adapter.supports(tp):
                return adapter
        return None

    def _adapter(self, tp: type) -> "DataAdapter":
        adapter = self._find_adapter(tp)
        if adapter is not None:
            return adapter
        msg = (
            f"no FSM data adapter supports {tp.__qualname__}: pass one in "
            f"Dispatcher(fsm_data_adapters=[...]) or FSMContext(adapters=[...])"
        )
        raise TypeError(msg)

    def _raw(self, adapter: "DataAdapter", flag: str) -> bool:
        """The RedisStorage JSON-bytes path (PD-36): a converter-core adapter (the built-in one,
        ``AttrsAdapter``), stdlib json codec."""
        from aiogram.fsm.data import _ConverterAdapter

        return isinstance(adapter, _ConverterAdapter) and getattr(self.storage, flag, False)

    def _load(self, adapter: "DataAdapter", tp: type[_T], data: Mapping[str, Any]) -> _T:
        from aiogram.fsm.data import FSMDataError
        from aiogram.utils.converters import ConversionError

        try:
            return adapter.load(tp, data, mode=self._mode)
        except ValueError as error:
            errors = error.errors if isinstance(error, ConversionError) else []
            raise FSMDataError(tp, data, errors) from error

    async def _load_raw(self, adapter: "DataAdapter", tp: type[_T]) -> _T:
        from aiogram.fsm.data import FSMDataError
        from aiogram.utils.converters import ConversionError

        raw_storage = cast(Any, self.storage)
        raw = await raw_storage._get_data_raw(self.key)
        try:
            return cast(_T, cast(Any, adapter).schema(tp).load_json(raw or b"{}"))
        except ConversionError as error:
            try:
                data = raw_storage._decode_data(raw) if raw else {}
            except ValueError:  # not JSON at all
                data = {}
            raise FSMDataError(tp, data if isinstance(data, dict) else {}, error.errors) from error
