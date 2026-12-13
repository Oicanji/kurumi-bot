from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from kurumi.core.errors import ValidationError
from kurumi.core.events import DomainEvent, EventBusProtocol
from kurumi.db.interfaces import DatabaseProtocol
from kurumi.db.repositories.community_repo import (
    CommunityRepository,
    GiveawayRecord,
    PollRecord,
)
from kurumi.db.repositories.economy_repo import EconomyRepository

BIRTHDAY_COIN_GIFT = 500


@dataclass(slots=True)
class GiveawayEndResult:
    giveaway: GiveawayRecord
    winner_ids: list[int]
    total_entries: int


@dataclass(slots=True)
class PollEndResult:
    poll: PollRecord
    tally: dict[int, int]
    total_votes: int


class CommunityService:
    """Handles birthdays, giveaways, suggestions, starboard, and polls."""

    def __init__(
        self,
        db: DatabaseProtocol,
        community_repo: CommunityRepository,
        economy_repo: EconomyRepository,
        event_bus: EventBusProtocol,
    ) -> None:
        self._db = db
        self._repo = community_repo
        self._economy_repo = economy_repo
        self._event_bus = event_bus

    # --- Birthdays ---
    async def set_birthday(self, user_id: int, day: int, month: int) -> None:
        try:
            # Validate calendar date using a leap year (2024 allows Feb 29)
            datetime(2024, month, day)
        except ValueError as exc:
            raise ValidationError("data de aniversário inválida. verifique o dia e o mês.") from exc
        await self._repo.set_birthday(user_id, month, day)

    async def process_todays_birthdays(
        self, *, now: datetime | None = None
    ) -> list[int]:
        """Find uncelebrated birthdays for today (UTC), award birthday coins, and mark celebrated."""
        current = now or datetime.now(UTC)
        rows = await self._repo.get_birthdays_for_date(current.month, current.day, current.year)
        celebrated: list[int] = []
        for row in rows:
            async with self._db.transaction() as conn:
                await self._economy_repo.credit_wallet_in_tx(
                    conn,
                    row.user_id,
                    BIRTHDAY_COIN_GIFT,
                    source="birthday_gift",
                    reference_id=f"{current.year}",
                )
            await self._repo.mark_birthday_celebrated(row.user_id, current.year)
            celebrated.append(row.user_id)
        return celebrated

    # --- Giveaways ---
    async def create_giveaway(
        self,
        *,
        guild_id: int,
        channel_id: int,
        host_id: int,
        prize: str,
        duration_minutes: int,
        winners_count: int = 1,
        coin_reward: int = 0,
    ) -> tuple[int, str]:
        if duration_minutes < 1 or duration_minutes > 43200:
            raise ValidationError("a duração deve ser entre 1 minuto e 30 dias.")
        ends_at = (datetime.now(UTC) + timedelta(minutes=duration_minutes)).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ"
        )
        gid = await self._repo.create_giveaway(
            guild_id=guild_id,
            channel_id=channel_id,
            host_id=host_id,
            prize=prize.strip(),
            winners_count=max(1, winners_count),
            coin_reward=max(0, coin_reward),
            ends_at=ends_at,
        )
        return gid, ends_at

    async def finalize_due_giveaways(
        self, *, now: datetime | None = None
    ) -> list[GiveawayEndResult]:
        now_iso = (now or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        due = await self._repo.get_due_giveaways(now_iso)
        results: list[GiveawayEndResult] = []
        for gw in due:
            entries = await self._repo.get_giveaway_entries(gw.id)
            k = min(gw.winners_count, len(entries))
            winners = random.sample(entries, k) if k > 0 else []
            async with self._db.transaction() as conn:
                ended = await self._repo.mark_giveaway_ended_in_tx(conn, gw.id)
                if not ended:
                    continue
                if gw.coin_reward > 0:
                    for wid in winners:
                        await self._economy_repo.credit_wallet_in_tx(
                            conn,
                            wid,
                            gw.coin_reward,
                            source="giveaway_win",
                            reference_id=f"gw:{gw.id}",
                        )
            results.append(
                GiveawayEndResult(giveaway=gw, winner_ids=winners, total_entries=len(entries))
            )
        return results

    # --- Starboard ---
    async def record_starboard_highlight(
        self,
        *,
        source_message_id: int,
        guild_id: int,
        source_channel_id: int,
        author_id: int,
        starboard_message_id: int,
        star_count: int,
        is_new: bool,
    ) -> None:
        async with self._db.transaction() as conn:
            await self._repo.upsert_starboard_entry_in_tx(
                conn,
                source_message_id=source_message_id,
                guild_id=guild_id,
                source_channel_id=source_channel_id,
                author_id=author_id,
                starboard_message_id=starboard_message_id,
                star_count=star_count,
            )
            if is_new:
                await self._event_bus.enqueue_in_tx(
                    conn,
                    DomainEvent(
                        event_type="community.starboard_featured",
                        idempotency_key=f"starboard:{source_message_id}",
                        payload={"user_id": author_id, "stars": star_count},
                        durable=True,
                    ),
                )

    # --- Polls ---
    async def create_poll(
        self,
        *,
        guild_id: int,
        channel_id: int,
        author_id: int,
        question: str,
        options: list[str],
        duration_minutes: int,
        multi_select: bool = False,
    ) -> tuple[int, str]:
        cleaned = [o.strip() for o in options if o.strip()]
        if len(cleaned) < 2 or len(cleaned) > 5:
            raise ValidationError("informe entre 2 e 5 opções separadas por vírgula.")
        if duration_minutes < 1 or duration_minutes > 43200:
            raise ValidationError("a duração deve ser entre 1 minuto e 30 dias.")

        ends_at = (datetime.now(UTC) + timedelta(minutes=duration_minutes)).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ"
        )
        pid = await self._repo.create_poll(
            guild_id=guild_id,
            channel_id=channel_id,
            author_id=author_id,
            question=question.strip(),
            options=cleaned,
            multi_select=multi_select,
            ends_at=ends_at,
        )
        return pid, ends_at

    async def finalize_due_polls(self, *, now: datetime | None = None) -> list[PollEndResult]:
        now_iso = (now or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        due = await self._repo.get_due_polls(now_iso)
        results: list[PollEndResult] = []
        for poll in due:
            if not await self._repo.mark_poll_ended(poll.id):
                continue
            tally = await self._repo.get_poll_tally(poll.id)
            total = sum(tally.values())
            results.append(PollEndResult(poll=poll, tally=tally, total_votes=total))
        return results
