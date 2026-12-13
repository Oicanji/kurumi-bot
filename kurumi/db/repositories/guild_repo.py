from __future__ import annotations

import json
from collections import OrderedDict
from time import monotonic as _monotonic

import aiosqlite

from kurumi.db.interfaces import DatabaseProtocol, GuildSettings

DEFAULT_CACHE_TTL = 300.0
DEFAULT_CACHE_MAXSIZE = 128


class GuildSettingsRepository:
    """Repository for guild_settings with race-safe LRU+TTL caching."""

    def __init__(
        self,
        db: DatabaseProtocol,
        *,
        cache_ttl: float = DEFAULT_CACHE_TTL,
        cache_maxsize: int = DEFAULT_CACHE_MAXSIZE,
    ) -> None:
        self._db = db
        self._cache_ttl = max(0.0, float(cache_ttl))
        self._cache_maxsize = max(0, int(cache_maxsize))
        self._cache: OrderedDict[int, tuple[float, GuildSettings]] = OrderedDict()
        self._versions: dict[int, int] = {}
        self._global_version: int = 0

    def invalidate_cache(self, guild_id: int | None = None) -> None:
        if guild_id is None:
            self._global_version += 1
            self._versions.clear()
            self._cache.clear()
            return

        gid = int(guild_id)
        self._versions[gid] = self._versions.get(gid, 0) + 1
        self._cache.pop(gid, None)

    @staticmethod
    def _parse_role_ids(raw: str | None) -> list[int]:
        if not raw:
            return []
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return []
        if not isinstance(data, list):
            return []
        result: list[int] = []
        for item in data:
            try:
                rid = int(item)
            except (TypeError, ValueError):
                continue
            if rid not in result:
                result.append(rid)
        return result

    @classmethod
    def _row_to_model(cls, row: aiosqlite.Row) -> GuildSettings:
        return GuildSettings(
            guild_id=int(row["guild_id"]),
            log_channel_id=row["log_channel_id"],
            levelup_channel_id=row["levelup_channel_id"],
            welcome_channel_id=row["welcome_channel_id"],
            farewell_channel_id=row["farewell_channel_id"],
            birthday_channel_id=row["birthday_channel_id"],
            starboard_channel_id=row["starboard_channel_id"],
            suggestions_channel_id=row["suggestions_channel_id"],
            staff_role_ids=cls._parse_role_ids(row["staff_role_ids"]),
            feature_chat_xp_enabled=bool(row["feature_chat_xp_enabled"]),
            feature_welcome_enabled=bool(row["feature_welcome_enabled"]),
            feature_farewell_enabled=bool(row["feature_farewell_enabled"]),
        )

    async def get(self, guild_id: int) -> GuildSettings:
        gid = int(guild_id)
        cache_enabled = self._cache_ttl > 0 and self._cache_maxsize > 0

        if cache_enabled:
            cached = self._cache.get(gid)
            if cached is not None:
                expires_at, model = cached
                if _monotonic() < expires_at:
                    self._cache.move_to_end(gid)
                    return model
                self._cache.pop(gid, None)

        start_global = self._global_version
        start_local = self._versions.get(gid, 0)

        async with self._db.conn.execute(
            """
            SELECT
                guild_id,
                log_channel_id,
                levelup_channel_id,
                welcome_channel_id,
                farewell_channel_id,
                birthday_channel_id,
                starboard_channel_id,
                suggestions_channel_id,
                staff_role_ids,
                feature_chat_xp_enabled,
                feature_welcome_enabled,
                feature_farewell_enabled
            FROM guild_settings
            WHERE guild_id = ?
            """,
            (gid,),
        ) as cursor:
            row = await cursor.fetchone()

        model = self._row_to_model(row) if row is not None else GuildSettings(guild_id=gid)

        if (
            cache_enabled
            and self._global_version == start_global
            and self._versions.get(gid, 0) == start_local
        ):
            self._cache[gid] = (_monotonic() + self._cache_ttl, model)
            self._cache.move_to_end(gid)
            while len(self._cache) > self._cache_maxsize:
                self._cache.popitem(last=False)

        return model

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
    ) -> GuildSettings:
        gid = int(guild_id)
        serialized_staff: str | None = None
        if staff_role_ids is not None:
            unique_ids = list(dict.fromkeys(int(r) for r in staff_role_ids))
            serialized_staff = json.dumps(unique_ids)

        chat_xp = int(feature_chat_xp_enabled) if feature_chat_xp_enabled is not None else None
        welcome = int(feature_welcome_enabled) if feature_welcome_enabled is not None else None
        farewell = int(feature_farewell_enabled) if feature_farewell_enabled is not None else None

        async with self._db.transaction() as conn:
            await conn.execute(
                """
                INSERT INTO guild_settings (
                    guild_id,
                    log_channel_id,
                    levelup_channel_id,
                    welcome_channel_id,
                    farewell_channel_id,
                    birthday_channel_id,
                    starboard_channel_id,
                    suggestions_channel_id,
                    staff_role_ids,
                    feature_chat_xp_enabled,
                    feature_welcome_enabled,
                    feature_farewell_enabled,
                    updated_at
                )
                VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?,
                    COALESCE(?, '[]'),
                    COALESCE(?, 1),
                    COALESCE(?, 0),
                    COALESCE(?, 0),
                    strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                )
                ON CONFLICT(guild_id) DO UPDATE SET
                    log_channel_id = COALESCE(excluded.log_channel_id, guild_settings.log_channel_id),
                    levelup_channel_id = COALESCE(excluded.levelup_channel_id, guild_settings.levelup_channel_id),
                    welcome_channel_id = COALESCE(excluded.welcome_channel_id, guild_settings.welcome_channel_id),
                    farewell_channel_id = COALESCE(excluded.farewell_channel_id, guild_settings.farewell_channel_id),
                    birthday_channel_id = COALESCE(excluded.birthday_channel_id, guild_settings.birthday_channel_id),
                    starboard_channel_id = COALESCE(excluded.starboard_channel_id, guild_settings.starboard_channel_id),
                    suggestions_channel_id = COALESCE(excluded.suggestions_channel_id, guild_settings.suggestions_channel_id),
                    staff_role_ids = CASE
                        WHEN ? IS NOT NULL THEN ?
                        ELSE guild_settings.staff_role_ids
                    END,
                    feature_chat_xp_enabled = COALESCE(?, guild_settings.feature_chat_xp_enabled),
                    feature_welcome_enabled = COALESCE(?, guild_settings.feature_welcome_enabled),
                    feature_farewell_enabled = COALESCE(?, guild_settings.feature_farewell_enabled),
                    updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                """,
                (
                    gid,
                    log_channel_id,
                    levelup_channel_id,
                    welcome_channel_id,
                    farewell_channel_id,
                    birthday_channel_id,
                    starboard_channel_id,
                    suggestions_channel_id,
                    serialized_staff,
                    chat_xp,
                    welcome,
                    farewell,
                    serialized_staff,
                    serialized_staff,
                    chat_xp,
                    welcome,
                    farewell,
                ),
            )

        self.invalidate_cache(gid)
        return await self.get(gid)
