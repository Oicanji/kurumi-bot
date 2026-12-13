from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, runtime_checkable

import aiosqlite


@dataclass(slots=True)
class GuildSettings:
    """Typed configuration for a Discord server (single-server optimized, guild-keyed)."""

    guild_id: int
    log_channel_id: int | None = None
    levelup_channel_id: int | None = None
    welcome_channel_id: int | None = None
    farewell_channel_id: int | None = None
    birthday_channel_id: int | None = None
    starboard_channel_id: int | None = None
    suggestions_channel_id: int | None = None
    staff_role_ids: list[int] = field(default_factory=list)
    # Kira coexistence guardrails (ADR-0001): welcome/farewell OFF by default
    feature_chat_xp_enabled: bool = True
    feature_welcome_enabled: bool = False
    feature_farewell_enabled: bool = False


@dataclass(slots=True)
class OutboxEventRecord:
    """Persisted durable event row from domain_events_outbox."""

    id: int
    event_id: str
    event_type: str
    idempotency_key: str
    payload_json: str
    status: str
    attempts: int
    max_attempts: int
    next_retry_at: str
    last_error: str | None
    created_at: str
    processed_at: str | None


@dataclass(slots=True)
class OutboxHealthStats:
    """Operational counts for the durable event outbox."""

    pending: int = 0
    processing: int = 0
    completed: int = 0
    dead_letter: int = 0


@runtime_checkable
class DatabaseProtocol(Protocol):
    """Contract for the async SQLite engine and transaction manager."""

    db_path: Path

    @property
    def conn(self) -> aiosqlite.Connection: ...

    async def connect(self) -> None: ...

    async def close(self) -> None: ...

    def transaction(self) -> AbstractAsyncContextManager[aiosqlite.Connection]: ...

    async def create_verified_backup(
        self,
        dest_path: str | Path,
        *,
        verify_exact_counts: bool = False,
    ) -> Path: ...


@runtime_checkable
class GuildSettingsRepositoryProtocol(Protocol):
    """Contract for guild settings persistence and caching."""

    async def get(self, guild_id: int) -> GuildSettings: ...

    async def upsert(
        self,
        guild_id: int,
        *,
        log_channel_id: int | None = None,
        levelup_channel_id: int | None = None,
        welcome_channel_id: int | None = None,
        farewell_channel_id: int | None = None,
        birthday_channel_id: int | None = None,
        starboard_channel_id: int | None = None,
        suggestions_channel_id: int | None = None,
        staff_role_ids: list[int] | None = None,
        feature_chat_xp_enabled: bool | None = None,
        feature_welcome_enabled: bool | None = None,
        feature_farewell_enabled: bool | None = None,
    ) -> GuildSettings: ...

    def invalidate_cache(self, guild_id: int | None = None) -> None: ...


@runtime_checkable
class EventOutboxRepositoryProtocol(Protocol):
    """Contract for durable event outbox and idempotent consumer tracking."""

    async def enqueue_in_tx(
        self,
        conn: aiosqlite.Connection,
        *,
        event_id: str,
        event_type: str,
        idempotency_key: str,
        payload_json: str,
        max_attempts: int = 5,
    ) -> bool:
        """Insert a durable event inside an active transaction. Returns False if duplicate key."""
        ...

    async def fetch_due_events(self, *, limit: int = 50) -> list[OutboxEventRecord]: ...

    async def has_processed(self, handler_name: str, idempotency_key: str) -> bool: ...

    async def mark_handler_processed(
        self,
        conn: aiosqlite.Connection,
        *,
        handler_name: str,
        idempotency_key: str,
        event_id: str,
    ) -> bool:
        """Record (handler_name, idempotency_key) inside a transaction. Returns False if already recorded."""
        ...

    async def mark_completed(self, outbox_id: int) -> None: ...

    async def mark_retry_or_dead_letter(
        self,
        outbox_id: int,
        *,
        error_message: str,
        backoff_seconds: float,
    ) -> str:
        """Increment attempts; return new status ('pending' or 'dead_letter')."""
        ...

    async def get_health_stats(self) -> OutboxHealthStats: ...


# Re-export AsyncIterator for convenience in repository type annotations
__all__ = [
    "AsyncIterator",
    "DatabaseProtocol",
    "EventOutboxRepositoryProtocol",
    "GuildSettings",
    "GuildSettingsRepositoryProtocol",
    "OutboxEventRecord",
    "OutboxHealthStats",
]
