from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from kurumi.db.interfaces import DatabaseProtocol


@dataclass(slots=True)
class BirthdayRecord:
    user_id: int
    month: int
    day: int
    last_celebrated_year: int | None


@dataclass(slots=True)
class GiveawayRecord:
    id: int
    guild_id: int
    channel_id: int
    message_id: int | None
    host_id: int
    prize: str
    winners_count: int
    coin_reward: int
    ends_at: str
    status: str


@dataclass(slots=True)
class SuggestionRecord:
    id: int
    guild_id: int
    channel_id: int
    message_id: int | None
    author_id: int
    content: str
    status: str
    staff_note: str


@dataclass(slots=True)
class StarboardEntry:
    source_message_id: int
    guild_id: int
    source_channel_id: int
    author_id: int
    starboard_message_id: int
    star_count: int


@dataclass(slots=True)
class PollRecord:
    id: int
    guild_id: int
    channel_id: int
    message_id: int | None
    author_id: int
    question: str
    options: list[str]
    multi_select: bool
    ends_at: str
    status: str


class CommunityRepository:
    """Repository for birthdays, giveaways, suggestions, starboard, and polls."""

    def __init__(self, db: DatabaseProtocol) -> None:
        self._db = db

    # --- Birthdays ---
    async def set_birthday(self, user_id: int, month: int, day: int) -> None:
        uid = int(user_id)
        async with self._db.transaction() as conn:
            await conn.execute("INSERT OR IGNORE INTO users (user_id) VALUES (?)", (uid,))
            await conn.execute(
                """
                INSERT INTO user_birthdays (user_id, month, day)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    month = excluded.month,
                    day = excluded.day
                """,
                (uid, int(month), int(day)),
            )

    async def get_birthdays_for_date(self, month: int, day: int, year: int) -> list[BirthdayRecord]:
        async with self._db.conn.execute(
            """
            SELECT user_id, month, day, last_celebrated_year
            FROM user_birthdays
            WHERE month = ? AND day = ?
              AND (last_celebrated_year IS NULL OR last_celebrated_year < ?)
            """,
            (int(month), int(day), int(year)),
        ) as cur:
            rows = await cur.fetchall()
        return [
            BirthdayRecord(
                user_id=int(r["user_id"]),
                month=int(r["month"]),
                day=int(r["day"]),
                last_celebrated_year=r["last_celebrated_year"],
            )
            for r in rows
        ]

    async def mark_birthday_celebrated(self, user_id: int, year: int) -> None:
        async with self._db.transaction() as conn:
            await conn.execute(
                "UPDATE user_birthdays SET last_celebrated_year = ? WHERE user_id = ?",
                (int(year), int(user_id)),
            )

    async def list_all_birthdays(self) -> list[BirthdayRecord]:
        async with self._db.conn.execute(
            "SELECT user_id, month, day, last_celebrated_year FROM user_birthdays ORDER BY month ASC, day ASC"
        ) as cur:
            rows = await cur.fetchall()
        return [
            BirthdayRecord(
                user_id=int(r["user_id"]),
                month=int(r["month"]),
                day=int(r["day"]),
                last_celebrated_year=r["last_celebrated_year"],
            )
            for r in rows
        ]

    # --- Giveaways ---
    @staticmethod
    def _row_to_giveaway(r: Any) -> GiveawayRecord:
        return GiveawayRecord(
            id=int(r["id"]),
            guild_id=int(r["guild_id"]),
            channel_id=int(r["channel_id"]),
            message_id=r["message_id"],
            host_id=int(r["host_id"]),
            prize=str(r["prize"]),
            winners_count=int(r["winners_count"]),
            coin_reward=int(r["coin_reward"]),
            ends_at=str(r["ends_at"]),
            status=str(r["status"]),
        )

    async def create_giveaway(
        self,
        *,
        guild_id: int,
        channel_id: int,
        host_id: int,
        prize: str,
        winners_count: int,
        coin_reward: int,
        ends_at: str,
    ) -> int:
        async with (
            self._db.transaction() as conn,
            conn.execute(
                """
                INSERT INTO giveaways (guild_id, channel_id, host_id, prize, winners_count, coin_reward, ends_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                RETURNING id
                """,
                (int(guild_id), int(channel_id), int(host_id), prize, int(winners_count), int(coin_reward), ends_at),
            ) as cur,
        ):
            row = await cur.fetchone()
            assert row is not None
            return int(row[0])

    async def set_giveaway_message(self, giveaway_id: int, message_id: int) -> None:
        async with self._db.transaction() as conn:
            await conn.execute(
                "UPDATE giveaways SET message_id = ? WHERE id = ?",
                (int(message_id), int(giveaway_id)),
            )

    async def get_giveaway(self, giveaway_id: int) -> GiveawayRecord | None:
        async with self._db.conn.execute(
            """
            SELECT id, guild_id, channel_id, message_id, host_id, prize, winners_count, coin_reward, ends_at, status
            FROM giveaways WHERE id = ?
            """,
            (int(giveaway_id),),
        ) as cur:
            row = await cur.fetchone()
        return self._row_to_giveaway(row) if row is not None else None

    async def toggle_giveaway_entry(self, giveaway_id: int, user_id: int) -> tuple[bool, int]:
        gid, uid = int(giveaway_id), int(user_id)
        async with self._db.transaction() as conn:
            async with conn.execute(
                "SELECT 1 FROM giveaway_entries WHERE giveaway_id = ? AND user_id = ?",
                (gid, uid),
            ) as cur:
                exists = (await cur.fetchone()) is not None

            if exists:
                await conn.execute(
                    "DELETE FROM giveaway_entries WHERE giveaway_id = ? AND user_id = ?",
                    (gid, uid),
                )
                joined = False
            else:
                await conn.execute(
                    "INSERT OR IGNORE INTO giveaway_entries (giveaway_id, user_id) VALUES (?, ?)",
                    (gid, uid),
                )
                joined = True

            async with conn.execute(
                "SELECT COUNT(*) FROM giveaway_entries WHERE giveaway_id = ?", (gid,)
            ) as c2:
                r2 = await c2.fetchone()
                total = int(r2[0]) if r2 else 0
        return joined, total

    async def get_due_giveaways(self, now_iso: str) -> list[GiveawayRecord]:
        async with self._db.conn.execute(
            """
            SELECT id, guild_id, channel_id, message_id, host_id, prize, winners_count, coin_reward, ends_at, status
            FROM giveaways
            WHERE status = 'active' AND ends_at <= ?
            """,
            (now_iso,),
        ) as cur:
            rows = await cur.fetchall()
        return [self._row_to_giveaway(r) for r in rows]

    async def get_giveaway_entries(self, giveaway_id: int) -> list[int]:
        async with self._db.conn.execute(
            "SELECT user_id FROM giveaway_entries WHERE giveaway_id = ?",
            (int(giveaway_id),),
        ) as cur:
            rows = await cur.fetchall()
        return [int(r["user_id"]) for r in rows]

    async def mark_giveaway_ended_in_tx(self, conn: Any, giveaway_id: int) -> bool:
        cur = await conn.execute(
            "UPDATE giveaways SET status = 'ended' WHERE id = ? AND status = 'active'",
            (int(giveaway_id),),
        )
        return cur.rowcount == 1

    # --- Suggestions ---
    async def create_suggestion(
        self, *, guild_id: int, channel_id: int, author_id: int, content: str
    ) -> int:
        async with self._db.transaction() as conn, conn.execute(
            """
                INSERT INTO suggestions (guild_id, channel_id, author_id, content)
                VALUES (?, ?, ?, ?)
                RETURNING id
                """,
            (int(guild_id), int(channel_id), int(author_id), content),
        ) as cur:
            row = await cur.fetchone()
            assert row is not None
            return int(row[0])

    async def set_suggestion_message(self, suggestion_id: int, message_id: int) -> None:
        async with self._db.transaction() as conn:
            await conn.execute(
                "UPDATE suggestions SET message_id = ? WHERE id = ?",
                (int(message_id), int(suggestion_id)),
            )

    async def get_suggestion(self, suggestion_id: int) -> SuggestionRecord | None:
        async with self._db.conn.execute(
            "SELECT id, guild_id, channel_id, message_id, author_id, content, status, staff_note FROM suggestions WHERE id = ?",
            (int(suggestion_id),),
        ) as cur:
            r = await cur.fetchone()
        if r is None:
            return None
        return SuggestionRecord(
            id=int(r["id"]),
            guild_id=int(r["guild_id"]),
            channel_id=int(r["channel_id"]),
            message_id=r["message_id"],
            author_id=int(r["author_id"]),
            content=str(r["content"]),
            status=str(r["status"]),
            staff_note=str(r["staff_note"]),
        )

    async def vote_suggestion(self, suggestion_id: int, user_id: int, vote: int) -> tuple[int, int]:
        sid, uid = int(suggestion_id), int(user_id)
        async with self._db.transaction() as conn:
            await conn.execute(
                """
                INSERT INTO suggestion_votes (suggestion_id, user_id, vote)
                VALUES (?, ?, ?)
                ON CONFLICT(suggestion_id, user_id) DO UPDATE SET vote = excluded.vote
                """,
                (sid, uid, int(vote)),
            )
            async with conn.execute(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN vote = 1 THEN 1 ELSE 0 END), 0) AS ups,
                    COALESCE(SUM(CASE WHEN vote = -1 THEN 1 ELSE 0 END), 0) AS downs
                FROM suggestion_votes
                WHERE suggestion_id = ?
                """,
                (sid,),
            ) as cur:
                row = await cur.fetchone()
                assert row is not None
                return int(row["ups"]), int(row["downs"])

    async def update_suggestion_status(
        self, suggestion_id: int, status: str, staff_note: str = ""
    ) -> None:
        async with self._db.transaction() as conn:
            await conn.execute(
                "UPDATE suggestions SET status = ?, staff_note = ? WHERE id = ?",
                (status, staff_note, int(suggestion_id)),
            )

    # --- Starboard ---
    async def get_starboard_entry(self, source_message_id: int) -> StarboardEntry | None:
        async with self._db.conn.execute(
            """
            SELECT source_message_id, guild_id, source_channel_id, author_id, starboard_message_id, star_count
            FROM starboard_entries
            WHERE source_message_id = ?
            """,
            (int(source_message_id),),
        ) as cur:
            r = await cur.fetchone()
        if r is None:
            return None
        return StarboardEntry(
            source_message_id=int(r["source_message_id"]),
            guild_id=int(r["guild_id"]),
            source_channel_id=int(r["source_channel_id"]),
            author_id=int(r["author_id"]),
            starboard_message_id=int(r["starboard_message_id"]),
            star_count=int(r["star_count"]),
        )

    async def upsert_starboard_entry_in_tx(
        self,
        conn: Any,
        *,
        source_message_id: int,
        guild_id: int,
        source_channel_id: int,
        author_id: int,
        starboard_message_id: int,
        star_count: int,
    ) -> None:
        await conn.execute(
            """
            INSERT INTO starboard_entries (
                source_message_id, guild_id, source_channel_id, author_id, starboard_message_id, star_count
            )
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_message_id) DO UPDATE SET
                starboard_message_id = excluded.starboard_message_id,
                star_count = excluded.star_count
            """,
            (
                int(source_message_id),
                int(guild_id),
                int(source_channel_id),
                int(author_id),
                int(starboard_message_id),
                int(star_count),
            ),
        )

    # --- Polls ---
    @staticmethod
    def _row_to_poll(r: Any) -> PollRecord:
        return PollRecord(
            id=int(r["id"]),
            guild_id=int(r["guild_id"]),
            channel_id=int(r["channel_id"]),
            message_id=r["message_id"],
            author_id=int(r["author_id"]),
            question=str(r["question"]),
            options=list(json.loads(str(r["options_json"]))),
            multi_select=bool(r["multi_select"]),
            ends_at=str(r["ends_at"]),
            status=str(r["status"]),
        )

    async def create_poll(
        self,
        *,
        guild_id: int,
        channel_id: int,
        author_id: int,
        question: str,
        options: list[str],
        multi_select: bool,
        ends_at: str,
    ) -> int:
        async with (
            self._db.transaction() as conn,
            conn.execute(
                """
                INSERT INTO polls (guild_id, channel_id, author_id, question, options_json, multi_select, ends_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                RETURNING id
                """,
                (
                    int(guild_id),
                    int(channel_id),
                    int(author_id),
                    question,
                    json.dumps(options),
                    int(multi_select),
                    ends_at,
                ),
            ) as cur,
        ):
            row = await cur.fetchone()
            assert row is not None
            return int(row[0])

    async def set_poll_message(self, poll_id: int, message_id: int) -> None:
        async with self._db.transaction() as conn:
            await conn.execute(
                "UPDATE polls SET message_id = ? WHERE id = ?",
                (int(message_id), int(poll_id)),
            )

    async def get_poll(self, poll_id: int) -> PollRecord | None:
        async with self._db.conn.execute(
            "SELECT id, guild_id, channel_id, message_id, author_id, question, options_json, multi_select, ends_at, status FROM polls WHERE id = ?",
            (int(poll_id),),
        ) as cur:
            row = await cur.fetchone()
        return self._row_to_poll(row) if row is not None else None

    async def vote_poll(
        self, poll_id: int, user_id: int, option_idx: int, *, multi_select: bool
    ) -> dict[int, int]:
        pid, uid, oidx = int(poll_id), int(user_id), int(option_idx)
        async with self._db.transaction() as conn:
            if not multi_select:
                await conn.execute(
                    "DELETE FROM poll_votes WHERE poll_id = ? AND user_id = ?",
                    (pid, uid),
                )
                await conn.execute(
                    "INSERT OR IGNORE INTO poll_votes (poll_id, user_id, option_idx) VALUES (?, ?, ?)",
                    (pid, uid, oidx),
                )
            else:
                async with conn.execute(
                    "SELECT 1 FROM poll_votes WHERE poll_id = ? AND user_id = ? AND option_idx = ?",
                    (pid, uid, oidx),
                ) as cur:
                    exists = (await cur.fetchone()) is not None
                if exists:
                    await conn.execute(
                        "DELETE FROM poll_votes WHERE poll_id = ? AND user_id = ? AND option_idx = ?",
                        (pid, uid, oidx),
                    )
                else:
                    await conn.execute(
                        "INSERT OR IGNORE INTO poll_votes (poll_id, user_id, option_idx) VALUES (?, ?, ?)",
                        (pid, uid, oidx),
                    )

        return await self.get_poll_tally(pid)

    async def get_poll_tally(self, poll_id: int) -> dict[int, int]:
        async with self._db.conn.execute(
            "SELECT option_idx, COUNT(*) AS cnt FROM poll_votes WHERE poll_id = ? GROUP BY option_idx",
            (int(poll_id),),
        ) as cur:
            rows = await cur.fetchall()
        return {int(r["option_idx"]): int(r["cnt"]) for r in rows}

    async def get_due_polls(self, now_iso: str) -> list[PollRecord]:
        async with self._db.conn.execute(
            "SELECT id, guild_id, channel_id, message_id, author_id, question, options_json, multi_select, ends_at, status FROM polls WHERE status = 'active' AND ends_at <= ?",
            (now_iso,),
        ) as cur:
            rows = await cur.fetchall()
        return [self._row_to_poll(r) for r in rows]

    async def mark_poll_ended(self, poll_id: int) -> bool:
        async with self._db.transaction() as conn:
            cur = await conn.execute(
                "UPDATE polls SET status = 'ended' WHERE id = ? AND status = 'active'",
                (int(poll_id),),
            )
            return cur.rowcount == 1
