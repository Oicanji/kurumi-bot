from __future__ import annotations

from kurumi.db.engine import Database
from kurumi.db.repositories.event_repo import EventOutboxRepository


async def test_outbox_enqueue_dedup_and_dead_letter(
    db: Database,
    event_repo: EventOutboxRepository,
) -> None:
    async with db.transaction() as conn:
        inserted = await event_repo.enqueue_in_tx(
            conn,
            event_id="evt-1",
            event_type="member.leveled_up",
            idempotency_key="level_up:1:5",
            payload_json='{"user_id":1,"level":5}',
            max_attempts=2,
        )
        dup = await event_repo.enqueue_in_tx(
            conn,
            event_id="evt-2",
            event_type="member.leveled_up",
            idempotency_key="level_up:1:5",
            payload_json='{"user_id":1,"level":5}',
            max_attempts=2,
        )

    assert inserted is True
    assert dup is False

    due = await event_repo.fetch_due_events()
    assert len(due) == 1
    rec = due[0]

    s1 = await event_repo.mark_retry_or_dead_letter(
        rec.id, error_message="err1", backoff_seconds=0.0
    )
    assert s1 == "pending"

    s2 = await event_repo.mark_retry_or_dead_letter(
        rec.id, error_message="err2", backoff_seconds=0.0
    )
    assert s2 == "dead_letter"

    stats = await event_repo.get_health_stats()
    assert stats.dead_letter == 1
    assert stats.pending == 0
