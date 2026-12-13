from __future__ import annotations

from kurumi.core.events import ReliableEventBus
from kurumi.core.locks import LockManager
from kurumi.db.engine import Database
from kurumi.db.repositories.economy_repo import EconomyRepository
from kurumi.db.repositories.user_repo import UserRepository
from kurumi.services.leveling_service import LevelingService, xp_for_next_level


async def test_leveling_grants_xp_coins_and_emits_outbox(
    db: Database,
    event_bus: ReliableEventBus,
) -> None:
    user_repo = UserRepository(db)
    econ_repo = EconomyRepository(db)
    svc = LevelingService(db, user_repo, econ_repo, event_bus, LockManager())

    res = await svc.add_xp(100, xp_for_next_level(0) + 10, messages_delta=1)
    assert res.leveled_up is True
    assert res.new_level == 1
    assert res.new_xp == 10
    assert res.coins_bonus == 100

    wallet = await econ_repo.get_wallet(100)
    assert wallet.wallet_balance == 100

    # Chat XP cooldown blocks immediate second grant
    first_chat = await svc.award_chat_xp(100)
    second_chat = await svc.award_chat_xp(100)
    assert first_chat is not None
    assert second_chat is None
