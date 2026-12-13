from __future__ import annotations

from pathlib import Path

import pytest

from kurumi.db.engine import Database
from kurumi.db.repositories.guild_repo import GuildSettingsRepository


async def test_wal_and_foreign_keys_enabled(tmp_path: Path) -> None:
    db = Database(tmp_path / "pragmas.db")
    await db.connect()
    try:
        async with db.conn.execute("PRAGMA journal_mode") as cur:
            mode = await cur.fetchone()
        assert mode is not None
        assert str(mode[0]).lower() == "wal"

        async with db.conn.execute("PRAGMA foreign_keys") as cur:
            fk = await cur.fetchone()
        assert fk is not None
        assert int(fk[0]) == 1
    finally:
        await db.close()


async def test_transaction_commits_and_rolls_back(db: Database) -> None:
    async with db.transaction() as conn:
        await conn.execute("INSERT INTO guild_settings (guild_id) VALUES (?)", (1001,))

    async with db.conn.execute("SELECT guild_id FROM guild_settings WHERE guild_id = 1001") as cur:
        assert await cur.fetchone() is not None

    with pytest.raises(RuntimeError, match="boom"):
        async with db.transaction() as conn:
            await conn.execute("INSERT INTO guild_settings (guild_id) VALUES (?)", (1002,))
            raise RuntimeError("boom")

    async with db.conn.execute("SELECT guild_id FROM guild_settings WHERE guild_id = 1002") as cur:
        assert await cur.fetchone() is None


async def test_verified_backup_preserves_data(db: Database, tmp_path: Path) -> None:
    repo = GuildSettingsRepository(db)
    await repo.upsert(42, log_channel_id=999, staff_role_ids=[10, 20])

    backup_path = tmp_path / "snapshot.db"
    created = await db.create_verified_backup(backup_path, verify_exact_counts=True)
    assert created == backup_path
    assert backup_path.exists()

    with pytest.raises(FileExistsError):
        await db.create_verified_backup(backup_path)


async def test_guild_settings_defaults_prevent_kira_overlap(
    guild_repo: GuildSettingsRepository,
) -> None:
    settings = await guild_repo.get(777)
    assert settings.guild_id == 777
    assert settings.feature_chat_xp_enabled is True
    assert settings.feature_welcome_enabled is False
    assert settings.feature_farewell_enabled is False

    updated = await guild_repo.upsert(
        777,
        log_channel_id=123,
        feature_welcome_enabled=True,
        staff_role_ids=[1, 2, 1],
    )
    assert updated.log_channel_id == 123
    assert updated.feature_welcome_enabled is True
    assert updated.feature_farewell_enabled is False
    assert updated.staff_role_ids == [1, 2]
