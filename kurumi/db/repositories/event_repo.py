from __future__ import annotations

from datetime import UTC, datetime, timedelta

import aiosqlite

from kurumi.db.interfaces import (
    DatabaseProtocol,
    OutboxEventRecord,
    OutboxHealthStats,
)


def _utc_now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class EventOutboxRepository:
    """SQLite repository for domain_events_outbox and processed_events."""

    def __init__(self, db: DatabaseProtocol) -> None:
        self._db = db

    @staticmethod
    def _row_to_record(row: aiosqlite.Row) -> OutboxEventRecord:
        return OutboxEventRecord(
            id=int(row["id"]),
            event_id=str(row["event_id"]),
            event_type=str(row["event_type"]),
            idempotency_key=str(row["idempotency_key"]),
            payload_json=str(row["payload_json"]),
            status=str(row["status"]),
            attempts=int(row["attempts"]),
            max_attempts=int(row["max_attempts"]),
            next_retry_at=str(row["next_retry_at"]),
            last_error=row["last_error"],
            created_at=str(row["created_at"]),
            processed_at=row["processed_at"],
        )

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
        now_iso = _utc_now_iso()
        cursor = await conn.execute(
            """
            INSERT OR IGNORE INTO domain_events_outbox (
                event_id,
                event_type,
                idempotency_key,
                payload_json,
                status,
                attempts,
                max_attempts,
                next_retry_at,
                created_at
            )
            VALUES (?, ?, ?, ?, 'pending', 0, ?, ?, ?)
            """,
            (
                event_id,
                event_type,
                idempotency_key,
                payload_json,
                max(1, int(max_attempts)),
                now_iso,
                now_iso,
            ),
        )
        return cursor.rowcount > 0

    async def fetch_due_events(self, *, limit: int = 50) -> list[OutboxEventRecord]:
        now_iso = _utc_now_iso()
        async with self._db.conn.execute(
            """
            SELECT
                id, event_id, event_type, idempotency_key, payload_json,
                status, attempts, max_attempts, next_retry_at, last_error,
                created_at, processed_at
            FROM domain_events_outbox
            WHERE status = 'pending' AND next_retry_at <= ?
            ORDER BY id ASC
            LIMIT ?
            """,
            (now_iso, max(1, int(limit))),
        ) as cursor:
            rows = await cursor.fetchall()
            return [self._row_to_record(row) for row in rows]

    async def has_processed(self, handler_name: str, idempotency_key: str) -> bool:
        async with self._db.conn.execute(
            """
            SELECT 1
            FROM processed_events
            WHERE handler_name = ? AND idempotency_key = ?
            """,
            (handler_name, idempotency_key),
        ) as cursor:
            return (await cursor.fetchone()) is not None

    async def mark_handler_processed(
        self,
        conn: aiosqlite.Connection,
        *,
        handler_name: str,
        idempotency_key: str,
        event_id: str,
    ) -> bool:
        cursor = await conn.execute(
            """
            INSERT OR IGNORE INTO processed_events (
                handler_name, idempotency_key, event_id
            )
            VALUES (?, ?, ?)
            """,
            (handler_name, idempotency_key, event_id),
        )
        return cursor.rowcount > 0

    async def mark_completed(self, outbox_id: int) -> None:
        now_iso = _utc_now_iso()
        async with self._db.transaction() as conn:
            await conn.execute(
                """
                UPDATE domain_events_outbox
                SET status = 'completed', processed_at = ?, last_error = NULL
                WHERE id = ?
                """,
                (now_iso, int(outbox_id)),
            )

    async def mark_retry_or_dead_letter(
        self,
        outbox_id: int,
        *,
        error_message: str,
        backoff_seconds: float,
    ) -> str:
        next_retry = (
            datetime.now(UTC) + timedelta(seconds=max(0.0, float(backoff_seconds)))
        ).strftime("%Y-%m-%dT%H:%M:%S.%fZ")

        async with self._db.transaction() as conn:
            async with conn.execute(
                "SELECT attempts, max_attempts FROM domain_events_outbox WHERE id = ?",
                (int(outbox_id),),
            ) as cursor:
                row = await cursor.fetchone()
            if row is None:
                return "missing"

            new_attempts = int(row["attempts"]) + 1
            max_attempts = int(row["max_attempts"])
            new_status = "dead_letter" if new_attempts >= max_attempts else "pending"

            await conn.execute(
                """
                UPDATE domain_events_outbox
                SET attempts = ?,
                    status = ?,
                    next_retry_at = ?,
                    last_error = ?
                WHERE id = ?
                """,
                (new_attempts, new_status, next_retry, error_message[:1000], int(outbox_id)),
            )
            return new_status

    async def get_health_stats(self) -> OutboxHealthStats:
        stats = OutboxHealthStats()
        async with self._db.conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM domain_events_outbox GROUP BY status"
        ) as cursor:
            for row in await cursor.fetchall():
                status = str(row["status"])
                cnt = int(row["cnt"])
                if status == "pending":
                    stats.pending = cnt
                elif status == "processing":
                    stats.processing = cnt
                elif status == "completed":
                    stats.completed = cnt
                elif status == "dead_letter":
                    stats.dead_letter = cnt
        return stats
