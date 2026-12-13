from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import AsyncIterator, Hashable
from contextlib import asynccontextmanager


class LockManager:
    """Bounded per-key asyncio.Lock registry to serialize critical per-user operations."""

    def __init__(self, *, maxsize: int = 4096) -> None:
        self._maxsize = max(1, int(maxsize))
        self._locks: OrderedDict[Hashable, asyncio.Lock] = OrderedDict()

    def _get_lock(self, key: Hashable) -> asyncio.Lock:
        lock = self._locks.get(key)
        if lock is not None:
            self._locks.move_to_end(key)
            return lock

        lock = asyncio.Lock()
        self._locks[key] = lock
        self._evict_idle()
        return lock

    def _evict_idle(self) -> None:
        if len(self._locks) <= self._maxsize:
            return
        for k in list(self._locks.keys()):
            if len(self._locks) <= self._maxsize:
                break
            if not self._locks[k].locked():
                self._locks.pop(k, None)

    @asynccontextmanager
    async def acquire(self, key: Hashable) -> AsyncIterator[None]:
        lock = self._get_lock(key)
        async with lock:
            yield
