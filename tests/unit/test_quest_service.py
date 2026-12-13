from __future__ import annotations

from kurumi.core.events import DomainEvent, ReliableEventBus
from kurumi.core.locks import LockManager
from kurumi.data.loader import CatalogRegistry
from kurumi.db.engine import Database
from kurumi.db.repositories.activity_repo import ActivityRepository
from kurumi.db.repositories.economy_repo import EconomyRepository
from kurumi.db.repositories.user_repo import UserRepository
from kurumi.services.leveling_service import LevelingService
from kurumi.services.quest_service import QuestService


async def test_quests_auto_progress_from_event_bus_and_claim_once(
    db: Database,
    event_bus: ReliableEventBus,
) -> None:
    user_repo = UserRepository(db)
    econ_repo = EconomyRepository(db)
    act_repo = ActivityRepository(db)
    catalogs = CatalogRegistry.load()
    locks = LockManager()

    leveling = LevelingService(db, user_repo, econ_repo, event_bus, locks)
    quest_svc = QuestService(db, act_repo, econ_repo, leveling, catalogs, event_bus)
    quest_svc.register_handlers()

    # Emit 2 work_completed events -> completes daily_work_2 (target=2, +300 coins, +40 xp)
    async with db.transaction() as conn:
        for i in range(1, 3):
            await event_bus.enqueue_in_tx(
                conn,
                DomainEvent(
                    event_type="economy.work_completed",
                    idempotency_key=f"qtest_work:{i}",
                    payload={"user_id": 88, "shifts_total": i},
                    durable=True,
                ),
            )
    await event_bus.dispatch_due_outbox()

    summary1 = await quest_svc.claim_completed(88)
    assert summary1.claimed_count == 1
    assert summary1.total_coins == 300
    assert summary1.total_xp == 40

    # Second claim is idempotent no-op
    summary2 = await quest_svc.claim_completed(88)
    assert summary2.claimed_count == 0
    assert (await econ_repo.get_wallet(88)).wallet_balance == 300
