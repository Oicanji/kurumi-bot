from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from kurumi.core.errors import CooldownActiveError, InsufficientFundsError
from kurumi.core.events import ReliableEventBus
from kurumi.core.locks import LockManager
from kurumi.db.engine import Database
from kurumi.db.repositories.economy_repo import EconomyRepository
from kurumi.db.repositories.user_repo import UserRepository
from kurumi.services.economy_service import EconomyService


async def test_daily_streak_and_cooldown(
    db: Database,
    event_bus: ReliableEventBus,
) -> None:
    svc = EconomyService(db, UserRepository(db), EconomyRepository(db), event_bus, LockManager())
    t0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)

    d1 = await svc.claim_daily(10, now=t0)
    assert d1.streak == 1
    assert d1.coins_awarded == 300

    with pytest.raises(CooldownActiveError):
        await svc.claim_daily(10, now=t0 + timedelta(hours=5))

    d2 = await svc.claim_daily(10, now=t0 + timedelta(hours=25))
    assert d2.streak == 2
    assert d2.coins_awarded == 350


async def test_deposit_withdraw_and_concurrent_double_spend_prevention(
    db: Database,
    event_bus: ReliableEventBus,
) -> None:
    econ_repo = EconomyRepository(db)
    svc = EconomyService(db, UserRepository(db), econ_repo, event_bus, LockManager())

    async with db.transaction() as conn:
        await econ_repo.credit_wallet_in_tx(conn, 1, 1000, source="test")

    w = await svc.deposit(1, 400)
    assert w.wallet_balance == 600
    assert w.bank_balance == 400

    w = await svc.withdraw(1, 100)
    assert w.wallet_balance == 700
    assert w.bank_balance == 300

    # Concurrent /pay of 500 twice from 700 wallet: exactly ONE must succeed!
    results = await asyncio.gather(
        svc.pay(1, 2, 500),
        svc.pay(1, 2, 500),
        return_exceptions=True,
    )
    successes = [r for r in results if not isinstance(r, BaseException)]
    failures = [r for r in results if isinstance(r, InsufficientFundsError)]
    assert len(successes) == 1
    assert len(failures) == 1

    sender_w = await econ_repo.get_wallet(1)
    recv_w = await econ_repo.get_wallet(2)
    assert sender_w.wallet_balance == 200
    assert recv_w.wallet_balance == 500
