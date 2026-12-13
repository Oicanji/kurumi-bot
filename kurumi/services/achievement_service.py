from __future__ import annotations

import logging

from kurumi.core.events import DomainEvent, EventBusProtocol
from kurumi.data.loader import CatalogRegistry
from kurumi.db.interfaces import DatabaseProtocol
from kurumi.db.repositories.economy_repo import EconomyRepository
from kurumi.db.repositories.user_repo import UserRepository

logger = logging.getLogger("kurumi.services.achievements")


class AchievementService:
    """Evaluates declarative achievements from durable domain events and credits rewards idempotently."""

    def __init__(
        self,
        db: DatabaseProtocol,
        user_repo: UserRepository,
        economy_repo: EconomyRepository,
        catalogs: CatalogRegistry,
        event_bus: EventBusProtocol,
    ) -> None:
        self._db = db
        self._user_repo = user_repo
        self._economy_repo = economy_repo
        self._catalogs = catalogs
        self._event_bus = event_bus

    def register_handlers(self) -> None:
        """Subscribe to all event types referenced by achievements.json."""
        event_types = {a.trigger_event for a in self._catalogs.achievements.values()}
        for event_type in sorted(event_types):
            self._event_bus.subscribe(
                event_type,
                f"achievements:{event_type}",
                self._handle_event,
            )

    async def _handle_event(self, event: DomainEvent) -> None:
        raw_uid = event.payload.get("user_id")
        if raw_uid is None:
            return
        user_id = int(raw_uid)

        # If a level_up event originated from Kira's /dar-xp, also credit Kurumi's level-up coin bonus idempotently.
        if (
            event.event_type == "progression.level_up"
            and event.payload.get("source") == "kira_admin"
            and event.payload.get("level") is not None
        ):
            reached_lvl = max(1, int(event.payload["level"]))
            bonus = 100 * reached_lvl
            async with self._db.transaction() as conn:
                await self._economy_repo.credit_wallet_in_tx(
                    conn,
                    user_id,
                    bonus,
                    source="level_up_kira",
                    reference_id=f"level:{reached_lvl}",
                )

        candidates = self._catalogs.achievements_for_event(event.event_type)
        for ach in candidates:
            raw_val = event.payload.get(ach.metric)
            if raw_val is None:
                continue
            try:
                value = int(raw_val)
            except (TypeError, ValueError):
                continue

            if value < ach.threshold:
                continue

            async with self._db.transaction() as conn:
                unlocked = await self._user_repo.unlock_achievement_in_tx(
                    conn, user_id, ach.achievement_id
                )
                if unlocked and ach.reward_coins > 0:
                    await self._economy_repo.credit_wallet_in_tx(
                        conn,
                        user_id,
                        ach.reward_coins,
                        source="achievement",
                        reference_id=ach.achievement_id,
                    )
                    logger.info(
                        "Unlocked achievement '%s' for user %s (+%d coins)",
                        ach.achievement_id,
                        user_id,
                        ach.reward_coins,
                    )
