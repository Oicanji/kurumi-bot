from __future__ import annotations

from kurumi.core.events import ReliableEventBus
from kurumi.core.locks import LockManager
from kurumi.data.loader import CatalogRegistry
from kurumi.db.engine import Database
from kurumi.db.repositories.economy_repo import EconomyRepository
from kurumi.db.repositories.user_repo import UserRepository
from kurumi.services.achievement_service import AchievementService
from kurumi.services.shop_service import ShopService


async def test_shop_buy_use_and_event_driven_achievement(
    db: Database,
    event_bus: ReliableEventBus,
) -> None:
    catalogs = CatalogRegistry.load()
    user_repo = UserRepository(db)
    econ_repo = EconomyRepository(db)
    locks = LockManager()

    ach_svc = AchievementService(db, user_repo, econ_repo, catalogs, event_bus)
    ach_svc.register_handlers()
    shop_svc = ShopService(db, user_repo, econ_repo, catalogs, event_bus, locks)

    async with db.transaction() as conn:
        await econ_repo.credit_wallet_in_tx(conn, 50, 3000, source="test")

    buy_res = await shop_svc.buy_item(50, "bank_expander", 1)
    assert buy_res.new_balance == 1500

    # Dispatch outbox -> unlocks "first_purchase" (+150 coins reward)
    await event_bus.dispatch_due_outbox()
    unlocked = await user_repo.get_achievements(50)
    assert [a.achievement_id for a in unlocked] == ["first_purchase"]
    w = await econ_repo.get_wallet(50)
    assert w.wallet_balance == 1650

    # Use bank_expander -> capacity increases by +2500
    use_res = await shop_svc.use_item(50, "bank_expander")
    assert "7,500" in use_res.message
    w2 = await econ_repo.get_wallet(50)
    assert w2.bank_capacity == 7500
    assert await econ_repo.get_inventory(50) == []
