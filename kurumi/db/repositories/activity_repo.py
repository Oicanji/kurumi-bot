from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from kurumi.db.interfaces import DatabaseProtocol


@dataclass(slots=True)
class ProfessionRecord:
    user_id: int
    job_id: str
    job_level: int
    job_xp: int
    shifts_total: int
    shift_chain: int
    last_shift_at: str | None


@dataclass(slots=True)
class UserQuestRecord:
    id: int
    user_id: int
    quest_id: str
    period_type: str
    period_key: str
    progress: int
    target: int
    status: str
    expires_at: str


@dataclass(slots=True)
class LotteryRoundRecord:
    id: int
    guild_id: int
    pot: int
    ticket_price: int
    status: str
    winner_id: int | None
    ends_at: str


class ActivityRepository:
    """Repository for professions, daily/weekly quests, and server lottery."""

    def __init__(self, db: DatabaseProtocol) -> None:
        self._db = db

    @staticmethod
    async def _ensure_user_in_tx(conn: Any, user_id: int) -> None:
        await conn.execute("INSERT OR IGNORE INTO users (user_id) VALUES (?)", (int(user_id),))

    # --- Professions ---
    async def get_profession(self, user_id: int) -> ProfessionRecord | None:
        async with self._db.conn.execute(
            """
            SELECT user_id, job_id, job_level, job_xp, shifts_total, shift_chain, last_shift_at
            FROM user_professions
            WHERE user_id = ?
            """,
            (int(user_id),),
        ) as cur:
            r = await cur.fetchone()
        if r is None:
            return None
        return ProfessionRecord(
            user_id=int(r["user_id"]),
            job_id=str(r["job_id"]),
            job_level=int(r["job_level"]),
            job_xp=int(r["job_xp"]),
            shifts_total=int(r["shifts_total"]),
            shift_chain=int(r["shift_chain"]),
            last_shift_at=r["last_shift_at"],
        )

    async def set_job(self, user_id: int, job_id: str) -> None:
        uid = int(user_id)
        async with self._db.transaction() as conn:
            await self._ensure_user_in_tx(conn, uid)
            await conn.execute(
                """
                INSERT INTO user_professions (user_id, job_id, job_level, job_xp, shifts_total, shift_chain)
                VALUES (?, ?, 1, 0, 0, 0)
                ON CONFLICT(user_id) DO UPDATE SET
                    job_id = excluded.job_id,
                    job_level = 1,
                    job_xp = 0,
                    shift_chain = 0
                """,
                (uid, job_id),
            )

    async def update_shift_in_tx(
        self,
        conn: Any,
        user_id: int,
        *,
        job_level: int,
        job_xp: int,
        shifts_total: int,
        shift_chain: int,
        last_shift_at: str,
    ) -> None:
        await conn.execute(
            """
            UPDATE user_professions
            SET job_level = ?, job_xp = ?, shifts_total = ?, shift_chain = ?, last_shift_at = ?
            WHERE user_id = ?
            """,
            (
                int(job_level),
                int(job_xp),
                int(shifts_total),
                int(shift_chain),
                last_shift_at,
                int(user_id),
            ),
        )

    # --- Quests ---
    @staticmethod
    def _row_to_quest(r: Any) -> UserQuestRecord:
        return UserQuestRecord(
            id=int(r["id"]),
            user_id=int(r["user_id"]),
            quest_id=str(r["quest_id"]),
            period_type=str(r["period_type"]),
            period_key=str(r["period_key"]),
            progress=int(r["progress"]),
            target=int(r["target"]),
            status=str(r["status"]),
            expires_at=str(r["expires_at"]),
        )

    async def ensure_quest_in_tx(
        self,
        conn: Any,
        *,
        user_id: int,
        quest_id: str,
        period_type: str,
        period_key: str,
        target: int,
        expires_at: str,
    ) -> None:
        uid = int(user_id)
        await self._ensure_user_in_tx(conn, uid)
        await conn.execute(
            """
            INSERT OR IGNORE INTO user_quests (
                user_id, quest_id, period_type, period_key, progress, target, status, expires_at
            )
            VALUES (?, ?, ?, ?, 0, ?, 'active', ?)
            """,
            (uid, quest_id, period_type, period_key, int(target), expires_at),
        )

    async def get_quests_for_periods(
        self, user_id: int, daily_key: str, weekly_key: str
    ) -> list[UserQuestRecord]:
        async with self._db.conn.execute(
            """
            SELECT id, user_id, quest_id, period_type, period_key, progress, target, status, expires_at
            FROM user_quests
            WHERE user_id = ? AND period_key IN (?, ?)
            ORDER BY period_type ASC, id ASC
            """,
            (int(user_id), daily_key, weekly_key),
        ) as cur:
            rows = await cur.fetchall()
        return [self._row_to_quest(r) for r in rows]

    async def increment_quest_in_tx(
        self,
        conn: Any,
        *,
        user_id: int,
        quest_id: str,
        period_key: str,
        delta: int = 1,
    ) -> None:
        await conn.execute(
            """
            UPDATE user_quests
            SET progress = CASE WHEN progress + ? >= target THEN target ELSE progress + ? END,
                status = CASE WHEN progress + ? >= target THEN 'completed' ELSE status END
            WHERE user_id = ? AND quest_id = ? AND period_key = ? AND status = 'active'
            """,
            (int(delta), int(delta), int(delta), int(user_id), quest_id, period_key),
        )

    async def claim_completed_quests_in_tx(
        self, conn: Any, user_id: int, daily_key: str, weekly_key: str
    ) -> list[UserQuestRecord]:
        async with conn.execute(
            """
            SELECT id, user_id, quest_id, period_type, period_key, progress, target, status, expires_at
            FROM user_quests
            WHERE user_id = ? AND period_key IN (?, ?) AND status = 'completed'
            """,
            (int(user_id), daily_key, weekly_key),
        ) as cur:
            rows = [self._row_to_quest(r) for r in await cur.fetchall()]

        for q in rows:
            await conn.execute(
                "UPDATE user_quests SET status = 'claimed' WHERE id = ? AND status = 'completed'",
                (q.id,),
            )
        return rows

    # --- Lottery ---
    @staticmethod
    def _row_to_lottery(r: Any) -> LotteryRoundRecord:
        return LotteryRoundRecord(
            id=int(r["id"]),
            guild_id=int(r["guild_id"]),
            pot=int(r["pot"]),
            ticket_price=int(r["ticket_price"]),
            status=str(r["status"]),
            winner_id=r["winner_id"],
            ends_at=str(r["ends_at"]),
        )

    async def get_open_lottery(self, guild_id: int) -> LotteryRoundRecord | None:
        async with self._db.conn.execute(
            """
            SELECT id, guild_id, pot, ticket_price, status, winner_id, ends_at
            FROM lottery_rounds
            WHERE guild_id = ? AND status = 'open'
            ORDER BY id DESC
            LIMIT 1
            """,
            (int(guild_id),),
        ) as cur:
            r = await cur.fetchone()
        return self._row_to_lottery(r) if r is not None else None

    async def create_lottery_in_tx(
        self, conn: Any, *, guild_id: int, ticket_price: int, ends_at: str
    ) -> int:
        async with conn.execute(
            """
            INSERT INTO lottery_rounds (guild_id, pot, ticket_price, status, ends_at)
            VALUES (?, 0, ?, 'open', ?)
            RETURNING id
            """,
            (int(guild_id), int(ticket_price), ends_at),
        ) as cur:
            row = await cur.fetchone()
            assert row is not None
            return int(row[0])

    async def add_lottery_tickets_in_tx(
        self, conn: Any, *, round_id: int, user_id: int, count: int, cost: int
    ) -> int:
        uid = int(user_id)
        await self._ensure_user_in_tx(conn, uid)
        await conn.execute(
            """
            INSERT INTO lottery_tickets (round_id, user_id, ticket_count)
            VALUES (?, ?, ?)
            ON CONFLICT(round_id, user_id) DO UPDATE SET
                ticket_count = lottery_tickets.ticket_count + excluded.ticket_count
            """,
            (int(round_id), uid, int(count)),
        )
        await conn.execute(
            "UPDATE lottery_rounds SET pot = pot + ? WHERE id = ?",
            (int(cost), int(round_id)),
        )
        async with conn.execute("SELECT pot FROM lottery_rounds WHERE id = ?", (int(round_id),)) as cur:
            r = await cur.fetchone()
            return int(r["pot"]) if r else int(cost)

    async def get_lottery_tickets(self, round_id: int) -> list[tuple[int, int]]:
        async with self._db.conn.execute(
            "SELECT user_id, ticket_count FROM lottery_tickets WHERE round_id = ?",
            (int(round_id),),
        ) as cur:
            rows = await cur.fetchall()
        return [(int(r["user_id"]), int(r["ticket_count"])) for r in rows]

    async def get_due_lotteries(self, now_iso: str) -> list[LotteryRoundRecord]:
        async with self._db.conn.execute(
            """
            SELECT id, guild_id, pot, ticket_price, status, winner_id, ends_at
            FROM lottery_rounds
            WHERE status = 'open' AND ends_at <= ?
            """,
            (now_iso,),
        ) as cur:
            rows = await cur.fetchall()
        return [self._row_to_lottery(r) for r in rows]

    async def close_lottery_in_tx(
        self, conn: Any, *, round_id: int, winner_id: int | None
    ) -> bool:
        cur = await conn.execute(
            """
            UPDATE lottery_rounds
            SET status = 'drawn', winner_id = ?
            WHERE id = ? AND status = 'open'
            """,
            (winner_id, int(round_id)),
        )
        return cur.rowcount == 1
