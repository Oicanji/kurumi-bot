from __future__ import annotations

from kurumi.core.events import DomainEvent, ReliableEventBus
from kurumi.data.loader import CatalogRegistry
from kurumi.db.engine import Database
from kurumi.db.pg_engine import translate_sql_to_postgres
from kurumi.db.repositories.economy_repo import EconomyRepository
from kurumi.db.repositories.user_repo import UserRepository
from kurumi.services.achievement_service import AchievementService


def test_translate_sql_to_postgres() -> None:
    sql = "INSERT OR IGNORE INTO users (user_id, bio) VALUES (?, ?)"
    pg = translate_sql_to_postgres(sql)
    assert pg == "INSERT INTO users (user_id, bio) VALUES ($1, $2) ON CONFLICT DO NOTHING"

    sql2 = "UPDATE users SET bio = 'hello?', updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE user_id = ?"
    pg2 = translate_sql_to_postgres(sql2)
    assert "'hello?'" in pg2
    assert "WHERE user_id = $1" in pg2
    assert "to_char(NOW() AT TIME ZONE 'UTC'" in pg2


async def test_shared_badges_crud_and_kira_level_up_event(
    db: Database,
    event_bus: ReliableEventBus,
) -> None:
    user_repo = UserRepository(db)
    econ_repo = EconomyRepository(db)
    catalogs = CatalogRegistry.load()
    ach_svc = AchievementService(db, user_repo, econ_repo, catalogs, event_bus)
    ach_svc.register_handlers()

    created, total = await user_repo.add_badge(77, "  Fundador  ", 1)
    assert (created, total) == (True, 1)
    created_dup, total_dup = await user_repo.add_badge(77, "fundador", 1)
    assert (created_dup, total_dup) == (False, 1)

    badges = await user_repo.get_badges(77)
    assert [b.name for b in badges] == ["fundador"]
    assert await user_repo.remove_badge(77, "FUNDADOR") is True
    assert await user_repo.get_badges(77) == []

    # Simulate durable level_up event inserted by Kira's /dar-xp
    async with db.transaction() as conn:
        await event_bus.enqueue_in_tx(
            conn,
            DomainEvent(
                event_type="progression.level_up",
                idempotency_key="level_up:77:1",
                payload={"user_id": 77, "level": 1, "source": "kira_admin"},
            ),
        )
    await event_bus.dispatch_due_outbox()

    w = await econ_repo.get_wallet(77)
    # 100 level-up bonus + 150 first_level achievement reward = 250
    assert w.wallet_balance == 250
    unlocked = await user_repo.get_achievements(77)
    assert [a.achievement_id for a in unlocked] == ["first_level"]
