from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from kurumi.db.interfaces import DatabaseProtocol


@dataclass(slots=True)
class MarriageRecord:
    id: int
    user_a: int
    user_b: int
    proposer_id: int
    status: str
    created_at: str
    married_at: str | None


@dataclass(slots=True)
class LoveTreeRecord:
    marriage_id: int
    name: str
    level: int
    xp: int
    last_watered_a: str | None
    last_watered_b: str | None


@dataclass(slots=True)
class CharismaRecord:
    user_id: int
    points: int = 0
    last_given_at: str | None = None


def canonical_pair(u1: int, u2: int) -> tuple[int, int]:
    a, b = int(u1), int(u2)
    return (a, b) if a < b else (b, a)


class SocialRepository:
    """Repository for social interactions, affinity, charisma, marriages, love trees, and blocks."""

    def __init__(self, db: DatabaseProtocol) -> None:
        self._db = db

    @staticmethod
    async def _ensure_user_in_tx(conn: Any, user_id: int) -> None:
        await conn.execute("INSERT OR IGNORE INTO users (user_id) VALUES (?)", (int(user_id),))

    # --- Blocklist ---
    async def is_blocked_between(self, u1: int, u2: int) -> bool:
        async with self._db.conn.execute(
            """
            SELECT 1 FROM user_blocks
            WHERE (blocker_id = ? AND blocked_id = ?)
               OR (blocker_id = ? AND blocked_id = ?)
            """,
            (int(u1), int(u2), int(u2), int(u1)),
        ) as cur:
            return (await cur.fetchone()) is not None

    async def add_block(self, blocker_id: int, blocked_id: int) -> bool:
        b1, b2 = int(blocker_id), int(blocked_id)
        async with self._db.transaction() as conn:
            await self._ensure_user_in_tx(conn, b1)
            await self._ensure_user_in_tx(conn, b2)
            cur = await conn.execute(
                "INSERT OR IGNORE INTO user_blocks (blocker_id, blocked_id) VALUES (?, ?)",
                (b1, b2),
            )
            return cur.rowcount > 0

    async def remove_block(self, blocker_id: int, blocked_id: int) -> bool:
        async with self._db.transaction() as conn:
            cur = await conn.execute(
                "DELETE FROM user_blocks WHERE blocker_id = ? AND blocked_id = ?",
                (int(blocker_id), int(blocked_id)),
            )
            return cur.rowcount > 0

    # --- Social counters & pair affinity ---
    async def record_interaction_in_tx(
        self,
        conn: Any,
        *,
        actor_id: int,
        target_id: int,
        action_type: str,
        affinity_gain: int = 5,
    ) -> tuple[int, int, int]:
        """Increment stats and return (target_received_count, pair_action_count, actor_total_given)."""
        aid, tid = int(actor_id), int(target_id)
        ua, ub = canonical_pair(aid, tid)
        await self._ensure_user_in_tx(conn, aid)
        await self._ensure_user_in_tx(conn, tid)

        await conn.execute(
            """
            INSERT INTO social_stats (user_id, action_type, given_count, received_count)
            VALUES (?, ?, 1, 0)
            ON CONFLICT(user_id, action_type) DO UPDATE SET
                given_count = social_stats.given_count + 1
            """,
            (aid, action_type),
        )
        await conn.execute(
            """
            INSERT INTO social_stats (user_id, action_type, given_count, received_count)
            VALUES (?, ?, 0, 1)
            ON CONFLICT(user_id, action_type) DO UPDATE SET
                received_count = social_stats.received_count + 1
            """,
            (tid, action_type),
        )
        await conn.execute(
            """
            INSERT INTO social_pair_stats (user_a, user_b, action_type, count, affinity_points)
            VALUES (?, ?, ?, 1, ?)
            ON CONFLICT(user_a, user_b, action_type) DO UPDATE SET
                count = social_pair_stats.count + 1,
                affinity_points = social_pair_stats.affinity_points + excluded.affinity_points
            """,
            (ua, ub, action_type, int(affinity_gain)),
        )

        async with conn.execute(
            "SELECT received_count FROM social_stats WHERE user_id = ? AND action_type = ?",
            (tid, action_type),
        ) as c1:
            r1 = await c1.fetchone()
            target_received = int(r1["received_count"]) if r1 else 1

        async with conn.execute(
            "SELECT count FROM social_pair_stats WHERE user_a = ? AND user_b = ? AND action_type = ?",
            (ua, ub, action_type),
        ) as c2:
            r2 = await c2.fetchone()
            pair_count = int(r2["count"]) if r2 else 1

        async with conn.execute(
            "SELECT SUM(given_count) FROM social_stats WHERE user_id = ?",
            (aid,),
        ) as c3:
            r3 = await c3.fetchone()
            actor_total = int(r3[0]) if r3 and r3[0] is not None else 1

        return target_received, pair_count, actor_total

    # --- Charisma (reputation) ---
    async def get_charisma(self, user_id: int) -> CharismaRecord:
        uid = int(user_id)
        async with self._db.conn.execute(
            "SELECT user_id, points, last_given_at FROM user_charisma WHERE user_id = ?",
            (uid,),
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return CharismaRecord(user_id=uid)
        return CharismaRecord(
            user_id=int(row["user_id"]),
            points=int(row["points"]),
            last_given_at=row["last_given_at"],
        )

    async def grant_charisma_in_tx(
        self, conn: Any, *, giver_id: int, target_id: int, now_iso: str
    ) -> int:
        gid, tid = int(giver_id), int(target_id)
        await self._ensure_user_in_tx(conn, gid)
        await self._ensure_user_in_tx(conn, tid)

        await conn.execute(
            """
            INSERT INTO user_charisma (user_id, points, last_given_at)
            VALUES (?, 0, ?)
            ON CONFLICT(user_id) DO UPDATE SET last_given_at = excluded.last_given_at
            """,
            (gid, now_iso),
        )
        await conn.execute(
            """
            INSERT INTO user_charisma (user_id, points)
            VALUES (?, 1)
            ON CONFLICT(user_id) DO UPDATE SET points = user_charisma.points + 1
            """,
            (tid,),
        )
        async with conn.execute(
            "SELECT points FROM user_charisma WHERE user_id = ?", (tid,)
        ) as cur:
            row = await cur.fetchone()
            return int(row["points"]) if row else 1

    # --- Marriages & Love Trees ---
    @staticmethod
    def _row_to_marriage(row: Any) -> MarriageRecord:
        return MarriageRecord(
            id=int(row["id"]),
            user_a=int(row["user_a"]),
            user_b=int(row["user_b"]),
            proposer_id=int(row["proposer_id"]),
            status=str(row["status"]),
            created_at=str(row["created_at"]),
            married_at=row["married_at"],
        )

    async def get_marriage_between(self, u1: int, u2: int) -> MarriageRecord | None:
        ua, ub = canonical_pair(u1, u2)
        async with self._db.conn.execute(
            """
            SELECT id, user_a, user_b, proposer_id, status, created_at, married_at
            FROM marriages
            WHERE user_a = ? AND user_b = ?
            """,
            (ua, ub),
        ) as cur:
            row = await cur.fetchone()
        return self._row_to_marriage(row) if row is not None else None

    async def get_active_marriage_for_user(self, user_id: int) -> MarriageRecord | None:
        uid = int(user_id)
        async with self._db.conn.execute(
            """
            SELECT id, user_a, user_b, proposer_id, status, created_at, married_at
            FROM marriages
            WHERE status = 'married' AND (user_a = ? OR user_b = ?)
            ORDER BY id ASC
            LIMIT 1
            """,
            (uid, uid),
        ) as cur:
            row = await cur.fetchone()
        return self._row_to_marriage(row) if row is not None else None

    async def create_or_reopen_proposal_in_tx(
        self, conn: Any, *, proposer_id: int, target_id: int
    ) -> int:
        ua, ub = canonical_pair(proposer_id, target_id)
        await self._ensure_user_in_tx(conn, ua)
        await self._ensure_user_in_tx(conn, ub)
        async with conn.execute(
            """
            INSERT INTO marriages (user_a, user_b, proposer_id, status)
            VALUES (?, ?, ?, 'pending')
            ON CONFLICT(user_a, user_b) DO UPDATE SET
                proposer_id = excluded.proposer_id,
                status = 'pending',
                married_at = NULL
            RETURNING id
            """,
            (ua, ub, int(proposer_id)),
        ) as cur:
            row = await cur.fetchone()
            assert row is not None
            return int(row[0])

    async def accept_marriage_in_tx(
        self, conn: Any, marriage_id: int, now_iso: str
    ) -> None:
        mid = int(marriage_id)
        await conn.execute(
            "UPDATE marriages SET status = 'married', married_at = ? WHERE id = ?",
            (now_iso, mid),
        )
        await conn.execute(
            "INSERT OR IGNORE INTO love_trees (marriage_id) VALUES (?)",
            (mid,),
        )

    async def set_marriage_status_in_tx(self, conn: Any, marriage_id: int, status: str) -> None:
        await conn.execute(
            "UPDATE marriages SET status = ? WHERE id = ?",
            (status, int(marriage_id)),
        )

    async def get_love_tree(self, marriage_id: int) -> LoveTreeRecord | None:
        async with self._db.conn.execute(
            """
            SELECT marriage_id, name, level, xp, last_watered_a, last_watered_b
            FROM love_trees
            WHERE marriage_id = ?
            """,
            (int(marriage_id),),
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return None
        return LoveTreeRecord(
            marriage_id=int(row["marriage_id"]),
            name=str(row["name"]),
            level=int(row["level"]),
            xp=int(row["xp"]),
            last_watered_a=row["last_watered_a"],
            last_watered_b=row["last_watered_b"],
        )

    async def update_love_tree_in_tx(
        self,
        conn: Any,
        marriage_id: int,
        *,
        level: int,
        xp: int,
        last_watered_a: str | None,
        last_watered_b: str | None,
    ) -> None:
        await conn.execute(
            """
            UPDATE love_trees
            SET level = ?,
                xp = ?,
                last_watered_a = ?,
                last_watered_b = ?,
                updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            WHERE marriage_id = ?
            """,
            (int(level), int(xp), last_watered_a, last_watered_b, int(marriage_id)),
        )
