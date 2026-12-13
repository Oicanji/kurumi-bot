from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from kurumi.db.interfaces import DatabaseProtocol


@dataclass(slots=True)
class UserBadge:
    id: int
    user_id: int
    name: str
    granted_by: int
    created_at: str


@dataclass(slots=True)
class UserProfile:
    user_id: int
    bio: str = ""
    accent_color: str = ""
    banner_url: str = ""
    active_title: str = ""
    dm_notifications: bool = True


@dataclass(slots=True)
class UserProgression:
    user_id: int
    level: int = 0
    xp: int = 0
    total_xp: int = 0
    messages_count: int = 0
    daily_streak: int = 0
    best_daily_streak: int = 0
    last_daily_at: str | None = None


@dataclass(slots=True)
class UserAchievement:
    user_id: int
    achievement_id: str
    unlocked_at: str
    is_pinned: bool = False


class UserRepository:
    """Repository for users, user_progression, and user_achievements."""

    def __init__(self, db: DatabaseProtocol) -> None:
        self._db = db

    async def ensure_user_in_tx(self, conn: Any, user_id: int) -> None:
        uid = int(user_id)
        await conn.execute("INSERT OR IGNORE INTO users (user_id) VALUES (?)", (uid,))
        await conn.execute("INSERT OR IGNORE INTO user_progression (user_id) VALUES (?)", (uid,))

    async def get_profile(self, user_id: int) -> UserProfile:
        uid = int(user_id)
        async with self._db.conn.execute(
            """
            SELECT user_id, bio, accent_color, banner_url, active_title, dm_notifications
            FROM users
            WHERE user_id = ?
            """,
            (uid,),
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return UserProfile(user_id=uid)
        return UserProfile(
            user_id=int(row["user_id"]),
            bio=str(row["bio"]),
            accent_color=str(row["accent_color"]),
            banner_url=str(row["banner_url"]),
            active_title=str(row["active_title"]),
            dm_notifications=bool(row["dm_notifications"]),
        )

    async def update_profile(
        self,
        user_id: int,
        *,
        bio: str | None = None,
        accent_color: str | None = None,
        banner_url: str | None = None,
        active_title: str | None = None,
    ) -> UserProfile:
        uid = int(user_id)
        async with self._db.transaction() as conn:
            await self.ensure_user_in_tx(conn, uid)
            await conn.execute(
                """
                UPDATE users
                SET bio = COALESCE(?, bio),
                    accent_color = COALESCE(?, accent_color),
                    banner_url = COALESCE(?, banner_url),
                    active_title = COALESCE(?, active_title),
                    updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                WHERE user_id = ?
                """,
                (bio, accent_color, banner_url, active_title, uid),
            )
        return await self.get_profile(uid)

    async def set_active_title_in_tx(
        self, conn: Any, user_id: int, title: str
    ) -> None:
        uid = int(user_id)
        await self.ensure_user_in_tx(conn, uid)
        await conn.execute(
            """
            UPDATE users
            SET active_title = ?, updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            WHERE user_id = ?
            """,
            (title, uid),
        )

    async def get_progression(self, user_id: int) -> UserProgression:
        uid = int(user_id)
        async with self._db.conn.execute(
            """
            SELECT user_id, level, xp, total_xp, messages_count,
                   daily_streak, best_daily_streak, last_daily_at
            FROM user_progression
            WHERE user_id = ?
            """,
            (uid,),
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return UserProgression(user_id=uid)
        return UserProgression(
            user_id=int(row["user_id"]),
            level=int(row["level"]),
            xp=int(row["xp"]),
            total_xp=int(row["total_xp"]),
            messages_count=int(row["messages_count"]),
            daily_streak=int(row["daily_streak"]),
            best_daily_streak=int(row["best_daily_streak"]),
            last_daily_at=row["last_daily_at"],
        )

    async def update_progression_in_tx(
        self,
        conn: Any,
        user_id: int,
        *,
        level: int,
        xp: int,
        total_xp: int,
        messages_delta: int = 0,
    ) -> None:
        uid = int(user_id)
        await self.ensure_user_in_tx(conn, uid)
        await conn.execute(
            """
            UPDATE user_progression
            SET level = ?,
                xp = ?,
                total_xp = ?,
                messages_count = messages_count + ?,
                updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            WHERE user_id = ?
            """,
            (int(level), int(xp), int(total_xp), max(0, int(messages_delta)), uid),
        )

    async def update_daily_in_tx(
        self,
        conn: Any,
        user_id: int,
        *,
        daily_streak: int,
        best_daily_streak: int,
        last_daily_at: str,
    ) -> None:
        uid = int(user_id)
        await self.ensure_user_in_tx(conn, uid)
        await conn.execute(
            """
            UPDATE user_progression
            SET daily_streak = ?,
                best_daily_streak = ?,
                last_daily_at = ?,
                updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            WHERE user_id = ?
            """,
            (int(daily_streak), int(best_daily_streak), last_daily_at, uid),
        )

    async def get_xp_rank(self, user_id: int) -> int | None:
        prog = await self.get_progression(user_id)
        if prog.total_xp == 0 and prog.level == 0 and prog.xp == 0:
            return None
        async with self._db.conn.execute(
            """
            SELECT COUNT(*) + 1
            FROM user_progression
            WHERE level > ? OR (level = ? AND xp > ?)
            """,
            (prog.level, prog.level, prog.xp),
        ) as cur:
            row = await cur.fetchone()
            return int(row[0]) if row else 1

    async def get_xp_leaderboard(self, *, limit: int = 10) -> list[UserProgression]:
        async with self._db.conn.execute(
            """
            SELECT user_id, level, xp, total_xp, messages_count,
                   daily_streak, best_daily_streak, last_daily_at
            FROM user_progression
            WHERE total_xp > 0 OR level > 0 OR xp > 0
            ORDER BY level DESC, xp DESC, updated_at ASC
            LIMIT ?
            """,
            (max(1, int(limit)),),
        ) as cur:
            rows = await cur.fetchall()
        return [
            UserProgression(
                user_id=int(r["user_id"]),
                level=int(r["level"]),
                xp=int(r["xp"]),
                total_xp=int(r["total_xp"]),
                messages_count=int(r["messages_count"]),
                daily_streak=int(r["daily_streak"]),
                best_daily_streak=int(r["best_daily_streak"]),
                last_daily_at=r["last_daily_at"],
            )
            for r in rows
        ]

    async def get_achievements(self, user_id: int) -> list[UserAchievement]:
        async with self._db.conn.execute(
            """
            SELECT user_id, achievement_id, unlocked_at, is_pinned
            FROM user_achievements
            WHERE user_id = ?
            ORDER BY unlocked_at ASC
            """,
            (int(user_id),),
        ) as cur:
            rows = await cur.fetchall()
        return [
            UserAchievement(
                user_id=int(r["user_id"]),
                achievement_id=str(r["achievement_id"]),
                unlocked_at=str(r["unlocked_at"]),
                is_pinned=bool(r["is_pinned"]),
            )
            for r in rows
        ]

    async def unlock_achievement_in_tx(
        self,
        conn: Any,
        user_id: int,
        achievement_id: str,
    ) -> bool:
        uid = int(user_id)
        await self.ensure_user_in_tx(conn, uid)
        cur = await conn.execute(
            """
            INSERT OR IGNORE INTO user_achievements (user_id, achievement_id)
            VALUES (?, ?)
            """,
            (uid, achievement_id),
        )
        return cur.rowcount > 0

    async def get_badges(self, user_id: int) -> list[UserBadge]:
        async with self._db.conn.execute(
            """
            SELECT id, user_id, name, granted_by, created_at
            FROM user_badges
            WHERE user_id = ?
            ORDER BY id ASC
            """,
            (int(user_id),),
        ) as cur:
            rows = await cur.fetchall()
        return [
            UserBadge(
                id=int(r["id"]),
                user_id=int(r["user_id"]),
                name=str(r["name"]),
                granted_by=int(r["granted_by"]),
                created_at=str(r["created_at"]),
            )
            for r in rows
        ]

    async def add_badge(self, user_id: int, name: str, granted_by: int) -> tuple[bool, int]:
        uid = int(user_id)
        normalized = " ".join(name.strip().lower().split())
        async with self._db.transaction() as conn:
            await self.ensure_user_in_tx(conn, uid)
            cur = await conn.execute(
                """
                INSERT OR IGNORE INTO user_badges (user_id, name, granted_by)
                VALUES (?, ?, ?)
                """,
                (uid, normalized, int(granted_by)),
            )
            created = cur.rowcount > 0
            async with conn.execute(
                "SELECT COUNT(*) FROM user_badges WHERE user_id = ?",
                (uid,),
            ) as c2:
                row = await c2.fetchone()
                total = int(row[0]) if row else 0
        return created, total

    async def remove_badge(self, user_id: int, name: str) -> bool:
        uid = int(user_id)
        normalized = " ".join(name.strip().lower().split())
        async with self._db.transaction() as conn:
            cur = await conn.execute(
                "DELETE FROM user_badges WHERE user_id = ? AND name = ?",
                (uid, normalized),
            )
            return cur.rowcount > 0
