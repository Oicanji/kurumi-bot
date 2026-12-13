from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from kurumi.core.events import DomainEvent, EventBusProtocol
from kurumi.data.loader import CatalogRegistry
from kurumi.db.interfaces import DatabaseProtocol
from kurumi.db.repositories.activity_repo import ActivityRepository, UserQuestRecord
from kurumi.db.repositories.economy_repo import EconomyRepository
from kurumi.services.leveling_service import LevelingService


def current_period_keys(now: datetime | None = None) -> tuple[str, str, str, str]:
    """Return (daily_key, daily_expires_iso, weekly_key, weekly_expires_iso)."""
    dt = now or datetime.now(UTC)
    daily_key = dt.strftime("%Y-%m-%d")
    daily_exp = (dt.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)).strftime(
        "%Y-%m-%dT%H:%M:%S.%fZ"
    )
    iso_year, iso_week, iso_day = dt.isocalendar()
    weekly_key = f"{iso_year}-W{iso_week:02d}"
    days_to_monday = 8 - iso_day
    weekly_exp = (
        dt.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=days_to_monday)
    ).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return daily_key, daily_exp, weekly_key, weekly_exp


@dataclass(slots=True)
class QuestClaimSummary:
    claimed_count: int
    total_coins: int
    total_xp: int


class QuestService:
    """Manages daily & weekly quests auto-tracked via ReliableEventBus."""

    def __init__(
        self,
        db: DatabaseProtocol,
        activity_repo: ActivityRepository,
        economy_repo: EconomyRepository,
        leveling_service: LevelingService,
        catalogs: CatalogRegistry,
        event_bus: EventBusProtocol,
    ) -> None:
        self._db = db
        self._repo = activity_repo
        self._economy_repo = economy_repo
        self._leveling = leveling_service
        self._catalogs = catalogs
        self._event_bus = event_bus

    def register_handlers(self) -> None:
        event_types = {q.trigger_event for q in self._catalogs.quests.values()}
        for event_type in sorted(event_types):
            self._event_bus.subscribe(
                event_type,
                f"quests:{event_type}",
                self._handle_event,
            )

    async def get_or_init_quests(
        self, user_id: int, *, now: datetime | None = None
    ) -> list[UserQuestRecord]:
        daily_key, daily_exp, weekly_key, weekly_exp = current_period_keys(now)
        async with self._db.transaction() as conn:
            for q in self._catalogs.quests.values():
                pkey = daily_key if q.period_type == "daily" else weekly_key
                pexp = daily_exp if q.period_type == "daily" else weekly_exp
                await self._repo.ensure_quest_in_tx(
                    conn,
                    user_id=user_id,
                    quest_id=q.quest_id,
                    period_type=q.period_type,
                    period_key=pkey,
                    target=q.target,
                    expires_at=pexp,
                )
        return await self._repo.get_quests_for_periods(user_id, daily_key, weekly_key)

    async def _handle_event(self, event: DomainEvent) -> None:
        raw_uid = event.payload.get("user_id")
        if raw_uid is None:
            return
        uid = int(raw_uid)
        daily_key, daily_exp, weekly_key, weekly_exp = current_period_keys()

        matching = [q for q in self._catalogs.quests.values() if q.trigger_event == event.event_type]
        if not matching:
            return

        async with self._db.transaction() as conn:
            for q in matching:
                pkey = daily_key if q.period_type == "daily" else weekly_key
                pexp = daily_exp if q.period_type == "daily" else weekly_exp
                await self._repo.ensure_quest_in_tx(
                    conn,
                    user_id=uid,
                    quest_id=q.quest_id,
                    period_type=q.period_type,
                    period_key=pkey,
                    target=q.target,
                    expires_at=pexp,
                )
                await self._repo.increment_quest_in_tx(
                    conn, user_id=uid, quest_id=q.quest_id, period_key=pkey, delta=1
                )

    async def claim_completed(
        self, user_id: int, *, now: datetime | None = None
    ) -> QuestClaimSummary:
        uid = int(user_id)
        daily_key, _, weekly_key, _ = current_period_keys(now)
        total_coins = 0
        total_xp = 0

        async with self._db.transaction() as conn:
            claimed = await self._repo.claim_completed_quests_in_tx(
                conn, uid, daily_key, weekly_key
            )
            for rec in claimed:
                qdef = self._catalogs.quests.get(rec.quest_id)
                if qdef is None:
                    continue
                total_coins += qdef.reward_coins
                total_xp += qdef.reward_xp
                if qdef.reward_coins > 0:
                    await self._economy_repo.credit_wallet_in_tx(
                        conn,
                        uid,
                        qdef.reward_coins,
                        source="quest_reward",
                        reference_id=f"{rec.quest_id}:{rec.period_key}",
                    )

        if total_xp > 0:
            await self._leveling.add_xp(uid, total_xp, messages_delta=0)

        return QuestClaimSummary(
            claimed_count=len(claimed),
            total_coins=total_coins,
            total_xp=total_xp,
        )
