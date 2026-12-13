from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol, runtime_checkable

import aiosqlite

from kurumi.db.interfaces import (
    DatabaseProtocol,
    EventOutboxRepositoryProtocol,
    OutboxEventRecord,
)

logger = logging.getLogger("kurumi.events")


@dataclass(frozen=True, slots=True)
class DomainEvent:
    """Base typed event emitted by domain services."""

    event_type: str
    payload: dict[str, Any]
    idempotency_key: str
    durable: bool = True
    event_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    occurred_at: str = field(
        default_factory=lambda: datetime.now(UTC).isoformat()
    )


EventHandler = Callable[[DomainEvent], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class _RegisteredHandler:
    name: str
    callback: EventHandler


@runtime_checkable
class EventBusProtocol(Protocol):
    """Contract for subscribing to and publishing Kurumi domain events."""

    def subscribe(
        self,
        event_type: str,
        handler_name: str,
        callback: EventHandler,
    ) -> None: ...

    async def enqueue_in_tx(
        self,
        conn: aiosqlite.Connection,
        event: DomainEvent,
        *,
        max_attempts: int = 5,
    ) -> bool: ...

    async def publish_ephemeral(self, event: DomainEvent) -> None: ...

    async def dispatch_due_outbox(self, *, limit: int = 50) -> int: ...


class ReliableEventBus:
    """Hybrid Event Bus supporting ephemeral in-memory events and durable SQLite outbox events.

    - Durable events are written inside the caller's DB transaction via `enqueue_in_tx()`.
    - Outbox dispatch guarantees at-least-once delivery with idempotent per-handler tracking
      in `processed_events`, exponential backoff retries, and dead-letter preservation.
    """

    def __init__(
        self,
        db: DatabaseProtocol,
        outbox_repo: EventOutboxRepositoryProtocol,
        *,
        base_backoff_seconds: float = 5.0,
    ) -> None:
        self._db = db
        self._outbox_repo = outbox_repo
        self._base_backoff_seconds = max(0.1, float(base_backoff_seconds))
        self._handlers: dict[str, list[_RegisteredHandler]] = {}

    def subscribe(
        self,
        event_type: str,
        handler_name: str,
        callback: EventHandler,
    ) -> None:
        """Register a named handler for an event_type. Handler names must be unique per event_type."""
        bucket = self._handlers.setdefault(event_type, [])
        if any(h.name == handler_name for h in bucket):
            raise ValueError(
                f"Handler '{handler_name}' is already registered for event '{event_type}'."
            )
        bucket.append(_RegisteredHandler(name=handler_name, callback=callback))

    async def enqueue_in_tx(
        self,
        conn: aiosqlite.Connection,
        event: DomainEvent,
        *,
        max_attempts: int = 5,
    ) -> bool:
        """Persist a durable event atomically inside an open SQLite transaction."""
        if not event.idempotency_key.strip():
            raise ValueError("Durable events require a non-empty idempotency_key.")
        payload_json = json.dumps(event.payload, separators=(",", ":"), sort_keys=True)
        return await self._outbox_repo.enqueue_in_tx(
            conn,
            event_id=event.event_id,
            event_type=event.event_type,
            idempotency_key=event.idempotency_key,
            payload_json=payload_json,
            max_attempts=max_attempts,
        )

    async def publish_ephemeral(self, event: DomainEvent) -> None:
        """Dispatch a non-durable event in-memory with isolated per-handler error logging."""
        handlers = list(self._handlers.get(event.event_type, ()))
        for handler in handlers:
            try:
                await handler.callback(event)
            except Exception:
                logger.exception(
                    "Ephemeral event handler '%s' failed for event '%s' (%s)",
                    handler.name,
                    event.event_type,
                    event.event_id,
                )

    async def dispatch_due_outbox(self, *, limit: int = 50) -> int:
        """Process due durable outbox events with per-handler idempotency and retry/DLQ."""
        records = await self._outbox_repo.fetch_due_events(limit=limit)
        dispatched = 0
        for record in records:
            await self._process_outbox_record(record)
            dispatched += 1
        return dispatched

    async def _process_outbox_record(self, record: OutboxEventRecord) -> None:
        try:
            payload = json.loads(record.payload_json)
            if not isinstance(payload, dict):
                raise ValueError("Outbox payload must be a JSON object.")
        except Exception as exc:
            await self._outbox_repo.mark_retry_or_dead_letter(
                record.id,
                error_message=f"Invalid JSON payload: {exc}",
                backoff_seconds=self._compute_backoff(record.attempts),
            )
            return

        event = DomainEvent(
            event_id=record.event_id,
            event_type=record.event_type,
            idempotency_key=record.idempotency_key,
            payload=payload,
            durable=True,
            occurred_at=record.created_at,
        )

        handlers = list(self._handlers.get(record.event_type, ()))
        for handler in handlers:
            already_done = await self._outbox_repo.has_processed(
                handler.name, record.idempotency_key
            )
            if already_done:
                continue

            try:
                await handler.callback(event)
                async with self._db.transaction() as conn:
                    await self._outbox_repo.mark_handler_processed(
                        conn,
                        handler_name=handler.name,
                        idempotency_key=record.idempotency_key,
                        event_id=record.event_id,
                    )
            except Exception as exc:
                backoff = self._compute_backoff(record.attempts)
                new_status = await self._outbox_repo.mark_retry_or_dead_letter(
                    record.id,
                    error_message=f"{handler.name}: {type(exc).__name__}: {exc}",
                    backoff_seconds=backoff,
                )
                logger.warning(
                    "Durable event %s (%s) failed in handler '%s' (attempt %d/%d -> %s): %s",
                    record.event_id,
                    record.event_type,
                    handler.name,
                    record.attempts + 1,
                    record.max_attempts,
                    new_status,
                    exc,
                )
                return

        await self._outbox_repo.mark_completed(record.id)

    def _compute_backoff(self, attempts: int) -> float:
        return float(self._base_backoff_seconds * (2 ** max(0, attempts)))
