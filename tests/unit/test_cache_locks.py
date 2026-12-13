from __future__ import annotations

import asyncio

from kurumi.core.cache import BoundedTTLCache, CooldownManager
from kurumi.core.locks import LockManager


def test_bounded_ttl_cache_eviction() -> None:
    cache: BoundedTTLCache[str, int] = BoundedTTLCache(maxsize=2, ttl_seconds=60.0)
    cache.set("a", 1)
    cache.set("b", 2)
    cache.set("c", 3)
    assert cache.get("a") is None
    assert cache.get("b") == 2
    assert cache.get("c") == 3


def test_cooldown_manager() -> None:
    cd: CooldownManager[int] = CooldownManager(cooldown_seconds=60.0, maxsize=10)
    assert cd.check_and_trigger(1) == 0.0
    assert cd.check_and_trigger(1) > 0.0


async def test_lock_manager_serializes_same_key() -> None:
    locks = LockManager(maxsize=16)
    events: list[str] = []

    async def worker(tag: str) -> None:
        async with locks.acquire("user:1"):
            events.append(f"start:{tag}")
            await asyncio.sleep(0.02)
            events.append(f"end:{tag}")

    await asyncio.gather(worker("a"), worker("b"))
    assert events in (
        ["start:a", "end:a", "start:b", "end:b"],
        ["start:b", "end:b", "start:a", "end:a"],
    )
