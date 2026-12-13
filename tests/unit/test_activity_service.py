from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from kurumi.core.errors import CooldownActiveError, InsufficientFundsError, ValidationError
from kurumi.core.events import ReliableEventBus
from kurumi.core.locks import LockManager
from kurumi.data.loader import CatalogRegistry
from kurumi.db.engine import Database
from kurumi.db.repositories.activity_repo import ActivityRepository
from kurumi.db.repositories.economy_repo import EconomyRepository
from kurumi.db.repositories.user_repo import UserRepository
from kurumi.services.activity_service import ActivityService


async def test_jobs_gathering_crafting_trade_and_lottery(
    db: Database,
    event_bus: ReliableEventBus,
) -> None:
    user_repo = UserRepository(db)
    econ_repo = EconomyRepository(db)
    act_repo = ActivityRepository(db)
    catalogs = CatalogRegistry.load()
    svc = ActivityService(
        db,
        user_repo,
        econ_repo,
        act_repo,
        catalogs,
        event_bus,
        LockManager(),
        gather_cooldown_seconds=60.0,
    )

    # 1. Jobs & shift cooldown
    await svc.apply_job(1, "barista")
    t0 = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
    s1 = await svc.complete_shift(1, won=True, now=t0)
    assert s1.coins_earned == 220
    assert s1.shift_chain == 1
    with pytest.raises(CooldownActiveError):
        await svc.complete_shift(1, won=True, now=t0 + timedelta(minutes=10))

    # 2. Gathering requires tool
    with pytest.raises(ValidationError):
        await svc.gather(1, "mine", "mina_pedra")

    async with db.transaction() as conn:
        await econ_repo.add_item_in_tx(conn, 1, "picareta_madeira", 1)
    g1 = await svc.gather(1, "mine", "mina_pedra")
    assert g1.quantity >= 1
    with pytest.raises(CooldownActiveError):
        await svc.gather(1, "mine", "mina_pedra")

    # 3. Crafting atomic rollback on missing ingredients (even with enough coins), then success
    async with db.transaction() as conn:
        await econ_repo.credit_wallet_in_tx(conn, 1, 1000, source="test")
    with pytest.raises(ValidationError):
        await svc.craft(1, "picareta_ferro")
    # Coins were rolled back cleanly (still 1220)
    assert (await econ_repo.get_wallet(1)).wallet_balance == 1220

    async with db.transaction() as conn:
        await econ_repo.add_item_in_tx(conn, 1, "minerio_ferro", 5)
        await econ_repo.add_item_in_tx(conn, 1, "cristal_bruto", 2)
    c1 = await svc.craft(1, "picareta_ferro")
    assert c1.recipe.output_item_id == "picareta_ferro"

    # 4. Concurrent double-trade prevention (user 1 has 820 coins left, tries two 600-coin trades)
    results = await asyncio.gather(
        svc.execute_trade(user_a=1, user_b=2, coins_a=600),
        svc.execute_trade(user_a=1, user_b=2, coins_a=600),
        return_exceptions=True,
    )
    assert len([r for r in results if not isinstance(r, BaseException)]) == 1
    assert len([r for r in results if isinstance(r, InsufficientFundsError)]) == 1
    assert (await econ_repo.get_wallet(2)).wallet_balance == 600

    # 5. Lottery buy + weighted draw
    round_id, cost, pot = await svc.buy_lottery_tickets(100, 2, 2, now=t0)
    assert cost == 400
    assert pot == 400
    draws = await svc.finalize_due_lotteries(now=t0 + timedelta(hours=25))
    assert len(draws) == 1
    assert draws[0].round_record.id == round_id
    assert draws[0].winner_id == 2
    assert (await econ_repo.get_wallet(2)).wallet_balance == 600  # 600 - 400 + 400
