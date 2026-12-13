from __future__ import annotations

from kurumi.core.events import DomainEvent, ReliableEventBus
from kurumi.db.engine import Database
from kurumi.db.repositories.event_repo import EventOutboxRepository


async def test_durable_event_is_idempotent_across_retries(
    db: Database,
    event_repo: EventOutboxRepository,
    event_bus: ReliableEventBus,
) -> None:
    h1_calls = 0
    h2_calls = 0

    async def handler_one(_evt: DomainEvent) -> None:
        nonlocal h1_calls
        h1_calls += 1

    async def handler_two(_evt: DomainEvent) -> None:
        nonlocal h2_calls
        h2_calls += 1
        if h2_calls == 1:
            raise RuntimeError("transient failure")

    event_bus.subscribe("progression.level_up", "grant_coins", handler_one)
    event_bus.subscribe("progression.level_up", "grant_badge", handler_two)

    evt = DomainEvent(
        event_type="progression.level_up",
        idempotency_key="level_up:99:2",
        payload={"user_id": 99, "level": 2},
        durable=True,
    )
    async with db.transaction() as conn:
        assert await event_bus.enqueue_in_tx(conn, evt, max_attempts=3) is True

    # First dispatch: handler_one succeeds & is recorded; handler_two fails and schedules retry
    await event_bus.dispatch_due_outbox()
    assert h1_calls == 1
    assert h2_calls == 1

    # Force next_retry_at into the past to simulate backoff elapsed
    async with db.transaction() as conn:
        await conn.execute(
            "UPDATE domain_events_outbox SET next_retry_at = '2000-01-01T00:00:00.000000Z'"
        )

    # Second dispatch: handler_one MUST NOT re-run (idempotent!), handler_two succeeds
    await event_bus.dispatch_due_outbox()
    assert h1_calls == 1
    assert h2_calls == 2

    stats = await event_repo.get_health_stats()
    assert stats.completed == 1
    assert stats.pending == 0
    assert stats.dead_letter == 0


async def test_ephemeral_event_isolates_handler_errors(
    event_bus: ReliableEventBus,
) -> None:
    seen: list[str] = []

    async def bad_handler(_evt: DomainEvent) -> None:
        raise ValueError("boom")

    async def good_handler(evt: DomainEvent) -> None:
        seen.append(evt.event_id)

    event_bus.subscribe("ui.ping", "bad", bad_handler)
    event_bus.subscribe("ui.ping", "good", good_handler)

    evt = DomainEvent(
        event_type="ui.ping",
        idempotency_key="ping:1",
        payload={},
        durable=False,
    )
    await event_bus.publish_ephemeral(evt)
    assert seen == [evt.event_id]
