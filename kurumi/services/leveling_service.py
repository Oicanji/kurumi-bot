from __future__ import annotations

import random
from dataclasses import dataclass

from kurumi.core.cache import CooldownManager
from kurumi.core.events import DomainEvent, EventBusProtocol
from kurumi.core.locks import LockManager
from kurumi.db.interfaces import DatabaseProtocol
from kurumi.db.repositories.economy_repo import EconomyRepository
from kurumi.db.repositories.user_repo import UserRepository

CHAT_XP_COOLDOWN_SECONDS = 60.0
CHAT_XP_MIN = 15
CHAT_XP_MAX = 25
LEVEL_UP_COIN_BONUS_BASE = 100


def xp_for_next_level(level: int) -> int:
    lvl = max(0, int(level))
    return 5 * (lvl * lvl) + 50 * lvl + 100


def apply_xp_gain(current_xp: int, current_level: int, gain: int) -> tuple[int, int, int]:
    xp = max(0, current_xp) + max(0, gain)
    level = max(0, current_level)
    gained_levels = 0
    while True:
        needed = xp_for_next_level(level)
        if xp < needed:
            break
        xp -= needed
        level += 1
        gained_levels += 1
    return xp, level, gained_levels


@dataclass(slots=True)
class XpGrantResult:
    user_id: int
    xp_added: int
    old_level: int
    new_level: int
    new_xp: int
    xp_next: int
    coins_bonus: int

    @property
    def leveled_up(self) -> bool:
        return self.new_level > self.old_level


class LevelingService:
    """Manages XP, levels, level-up coin bonuses, and durable level_up events."""

    def __init__(
        self,
        db: DatabaseProtocol,
        user_repo: UserRepository,
        economy_repo: EconomyRepository,
        event_bus: EventBusProtocol,
        locks: LockManager,
        *,
        chat_cooldown_seconds: float = CHAT_XP_COOLDOWN_SECONDS,
    ) -> None:
        self._db = db
        self._user_repo = user_repo
        self._economy_repo = economy_repo
        self._event_bus = event_bus
        self._locks = locks
        self._chat_cooldowns: CooldownManager[int] = CooldownManager(
            cooldown_seconds=chat_cooldown_seconds,
            maxsize=10000,
        )

    async def award_chat_xp(self, user_id: int) -> XpGrantResult | None:
        """Award random chat XP if the user is not on cooldown."""
        if self._chat_cooldowns.check_and_trigger(int(user_id)) > 0.0:
            return None
        gain = random.randint(CHAT_XP_MIN, CHAT_XP_MAX)
        return await self.add_xp(user_id, gain, messages_delta=1)

    async def add_xp(
        self,
        user_id: int,
        amount: int,
        *,
        messages_delta: int = 0,
    ) -> XpGrantResult:
        uid = int(user_id)
        gain = max(0, int(amount))

        async with self._locks.acquire(f"user:{uid}"), self._db.transaction() as conn:
            prog = await self._user_repo.get_progression(uid)
            new_xp, new_level, gained_levels = apply_xp_gain(prog.xp, prog.level, gain)
            new_total = prog.total_xp + gain

            await self._user_repo.update_progression_in_tx(
                conn,
                uid,
                level=new_level,
                xp=new_xp,
                total_xp=new_total,
                messages_delta=messages_delta,
            )

            coins_bonus = 0
            if gained_levels > 0:
                for reached_lvl in range(prog.level + 1, new_level + 1):
                    bonus = LEVEL_UP_COIN_BONUS_BASE * reached_lvl
                    coins_bonus += bonus
                    await self._economy_repo.credit_wallet_in_tx(
                        conn,
                        uid,
                        bonus,
                        source="level_up",
                        reference_id=f"level:{reached_lvl}",
                    )
                    await self._event_bus.enqueue_in_tx(
                        conn,
                        DomainEvent(
                            event_type="progression.level_up",
                            idempotency_key=f"level_up:{uid}:{reached_lvl}",
                            payload={"user_id": uid, "level": reached_lvl},
                            durable=True,
                        ),
                    )

        return XpGrantResult(
            user_id=uid,
            xp_added=gain,
            old_level=prog.level,
            new_level=new_level,
            new_xp=new_xp,
            xp_next=xp_for_next_level(new_level),
            coins_bonus=coins_bonus,
        )
