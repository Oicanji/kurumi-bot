from __future__ import annotations

from collections import OrderedDict
from time import monotonic as _monotonic
from typing import TypeVar

K = TypeVar("K")
V = TypeVar("V")


class BoundedTTLCache[K, V]:
    """In-memory bounded LRU cache with per-entry TTL."""

    def __init__(self, *, maxsize: int = 1024, ttl_seconds: float = 300.0) -> None:
        self._maxsize = max(1, int(maxsize))
        self._ttl = max(0.0, float(ttl_seconds))
        self._store: OrderedDict[K, tuple[float, V]] = OrderedDict()

    def get(self, key: K) -> V | None:
        entry = self._store.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if _monotonic() >= expires_at:
            self._store.pop(key, None)
            return None
        self._store.move_to_end(key)
        return value

    def set(self, key: K, value: V, *, ttl_seconds: float | None = None) -> None:
        ttl = self._ttl if ttl_seconds is None else max(0.0, float(ttl_seconds))
        self._store[key] = (_monotonic() + ttl, value)
        self._store.move_to_end(key)
        while len(self._store) > self._maxsize:
            self._store.popitem(last=False)

    def delete(self, key: K) -> None:
        self._store.pop(key, None)

    def clear(self) -> None:
        self._store.clear()

    def __len__(self) -> int:
        return len(self._store)


class CooldownManager[K]:
    """Bounded cooldown tracker with automatic eviction."""

    def __init__(self, *, cooldown_seconds: float, maxsize: int = 10000) -> None:
        self._cooldown = max(0.0, float(cooldown_seconds))
        self._maxsize = max(1, int(maxsize))
        self._timestamps: OrderedDict[K, float] = OrderedDict()

    def remaining(self, key: K) -> float:
        last = self._timestamps.get(key)
        if last is None:
            return 0.0
        elapsed = _monotonic() - last
        if elapsed >= self._cooldown:
            self._timestamps.pop(key, None)
            return 0.0
        return self._cooldown - elapsed

    def trigger(self, key: K) -> None:
        self._timestamps[key] = _monotonic()
        self._timestamps.move_to_end(key)
        while len(self._timestamps) > self._maxsize:
            self._timestamps.popitem(last=False)

    def check_and_trigger(self, key: K) -> float:
        """Return remaining seconds if on cooldown, otherwise trigger and return 0.0."""
        rem = self.remaining(key)
        if rem > 0.0:
            return rem
        self.trigger(key)
        return 0.0
