from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from kurumi.core.events import ReliableEventBus
from kurumi.db.engine import Database
from kurumi.db.migrator import Migrator
from kurumi.db.repositories.event_repo import EventOutboxRepository
from kurumi.db.repositories.guild_repo import GuildSettingsRepository


@pytest.fixture
async def db(tmp_path: Path) -> AsyncIterator[Database]:
    database = Database(tmp_path / "test_kurumi.db")
    await database.connect()
    migrator = Migrator(database)
    await migrator.apply_pending()
    try:
        yield database
    finally:
        await database.close()


@pytest.fixture
def guild_repo(db: Database) -> GuildSettingsRepository:
    return GuildSettingsRepository(db)


@pytest.fixture
def event_repo(db: Database) -> EventOutboxRepository:
    return EventOutboxRepository(db)


@pytest.fixture
def event_bus(db: Database, event_repo: EventOutboxRepository) -> ReliableEventBus:
    return ReliableEventBus(db, event_repo, base_backoff_seconds=0.1)
