from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from kurumi.core.errors import CooldownActiveError, ValidationError
from kurumi.core.events import DomainEvent, EventBusProtocol
from kurumi.core.locks import LockManager
from kurumi.db.interfaces import DatabaseProtocol
from kurumi.db.repositories.economy_repo import EconomyRepository, Wallet
from kurumi.db.repositories.user_repo import UserRepository

DAILY_COOLDOWN_HOURS = 24
DAILY_STREAK_RESET_HOURS = 48
DAILY_BASE_COINS = 300
DAILY_STREAK_BONUS_PER_DAY = 50
DAILY_STREAK_BONUS_CAP = 500


@dataclass(slots=True)
class DailyClaimResult:
    user_id: int
    coins_awarded: int
    new_balance: int
    streak: int
    best_streak: int


@dataclass(slots=True)
class TransferResult:
    sender_id: int
    recipient_id: int
    amount: int
    sender_balance: int
    recipient_balance: int


class EconomyService:
    """Simple V1 single-currency ('coins') economy service with atomic ledger writes (ADR-0002)."""

    def __init__(
        self,
        db: DatabaseProtocol,
        user_repo: UserRepository,
        economy_repo: EconomyRepository,
        event_bus: EventBusProtocol,
        locks: LockManager,
    ) -> None:
        self._db = db
        self._user_repo = user_repo
        self._economy_repo = economy_repo
        self._event_bus = event_bus
        self._locks = locks

    async def get_wallet(self, user_id: int) -> Wallet:
        return await self._economy_repo.get_wallet(user_id)

    async def claim_daily(
        self, user_id: int, *, now: datetime | None = None
    ) -> DailyClaimResult:
        uid = int(user_id)
        current_time = now or datetime.now(UTC)

        async with self._locks.acquire(f"user:{uid}"), self._db.transaction() as conn:
            prog = await self._user_repo.get_progression(uid)

            if prog.last_daily_at:
                last_dt = datetime.fromisoformat(prog.last_daily_at.replace("Z", "+00:00"))
                elapsed = current_time - last_dt
                cooldown = timedelta(hours=DAILY_COOLDOWN_HOURS)
                if elapsed < cooldown:
                    remaining = (cooldown - elapsed).total_seconds()
                    hours = int(remaining // 3600)
                    minutes = int((remaining % 3600) // 60)
                    raise CooldownActiveError(
                        remaining,
                        user_message=(
                            f"você já resgatou seu /daily hoje. volte em `{hours}h {minutes}m`."
                        ),
                    )
                if elapsed <= timedelta(hours=DAILY_STREAK_RESET_HOURS):
                    new_streak = prog.daily_streak + 1
                else:
                    new_streak = 1
            else:
                new_streak = 1

            best_streak = max(prog.best_daily_streak, new_streak)
            streak_bonus = min(
                DAILY_STREAK_BONUS_CAP, (new_streak - 1) * DAILY_STREAK_BONUS_PER_DAY
            )
            reward = DAILY_BASE_COINS + streak_bonus
            now_iso = current_time.strftime("%Y-%m-%dT%H:%M:%S.%fZ")

            await self._user_repo.update_daily_in_tx(
                conn,
                uid,
                daily_streak=new_streak,
                best_daily_streak=best_streak,
                last_daily_at=now_iso,
            )
            new_balance = await self._economy_repo.credit_wallet_in_tx(
                conn,
                uid,
                reward,
                source="daily",
                reference_id=f"streak:{new_streak}",
            )
            day_key = current_time.strftime("%Y-%m-%d")
            await self._event_bus.enqueue_in_tx(
                conn,
                DomainEvent(
                    event_type="economy.daily_claimed",
                    idempotency_key=f"daily:{uid}:{day_key}:{new_streak}",
                    payload={"user_id": uid, "streak": new_streak, "coins": reward},
                    durable=True,
                ),
            )

        return DailyClaimResult(
            user_id=uid,
            coins_awarded=reward,
            new_balance=new_balance,
            streak=new_streak,
            best_streak=best_streak,
        )

    async def deposit(self, user_id: int, amount: int) -> Wallet:
        uid = int(user_id)
        async with self._locks.acquire(f"user:{uid}"), self._db.transaction() as conn:
            return await self._economy_repo.deposit_in_tx(conn, uid, amount)

    async def withdraw(self, user_id: int, amount: int) -> Wallet:
        uid = int(user_id)
        async with self._locks.acquire(f"user:{uid}"), self._db.transaction() as conn:
            return await self._economy_repo.withdraw_in_tx(conn, uid, amount)

    async def pay(self, sender_id: int, recipient_id: int, amount: int) -> TransferResult:
        sid = int(sender_id)
        rid = int(recipient_id)
        if sid == rid:
            raise ValidationError("você não pode transferir moedas para si mesmo.")
        if amount <= 0:
            raise ValidationError("a quantia para transferência deve ser maior que zero.")

        # Acquire locks in canonical order to prevent deadlocks on simultaneous A->B and B->A
        first, second = (sid, rid) if sid < rid else (rid, sid)
        tx_ref = uuid.uuid4().hex[:12]

        async with (
            self._locks.acquire(f"user:{first}"),
            self._locks.acquire(f"user:{second}"),
            self._db.transaction() as conn,
        ):
            sender_bal = await self._economy_repo.debit_wallet_in_tx(
                conn, sid, amount, source="pay_out", reference_id=f"to:{rid}:{tx_ref}"
            )
            recipient_bal = await self._economy_repo.credit_wallet_in_tx(
                conn, rid, amount, source="pay_in", reference_id=f"from:{sid}:{tx_ref}"
            )
            await self._event_bus.enqueue_in_tx(
                conn,
                DomainEvent(
                    event_type="economy.paid",
                    idempotency_key=f"pay:{sid}:{rid}:{tx_ref}",
                    payload={"user_id": sid, "recipient_id": rid, "amount": amount},
                    durable=True,
                ),
            )

        return TransferResult(
            sender_id=sid,
            recipient_id=rid,
            amount=amount,
            sender_balance=sender_bal,
            recipient_balance=recipient_bal,
        )
