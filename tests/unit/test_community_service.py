from __future__ import annotations

from datetime import UTC, datetime, timedelta

from kurumi.core.events import ReliableEventBus
from kurumi.data.loader import CatalogRegistry
from kurumi.db.engine import Database
from kurumi.db.repositories.community_repo import CommunityRepository
from kurumi.db.repositories.economy_repo import EconomyRepository
from kurumi.db.repositories.user_repo import UserRepository
from kurumi.services.achievement_service import AchievementService
from kurumi.services.community_service import BIRTHDAY_COIN_GIFT, CommunityService


async def test_birthday_giveaway_poll_and_starboard(
    db: Database,
    event_bus: ReliableEventBus,
) -> None:
    comm_repo = CommunityRepository(db)
    econ_repo = EconomyRepository(db)
    user_repo = UserRepository(db)
    catalogs = CatalogRegistry.load()

    ach_svc = AchievementService(db, user_repo, econ_repo, catalogs, event_bus)
    ach_svc.register_handlers()
    svc = CommunityService(db, comm_repo, econ_repo, event_bus)

    # 1. Birthday gift awarded once per year
    await svc.set_birthday(5, 13, 12)
    today = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
    assert await svc.process_todays_birthdays(now=today) == [5]
    assert await svc.process_todays_birthdays(now=today) == []
    assert (await econ_repo.get_wallet(5)).wallet_balance == BIRTHDAY_COIN_GIFT

    # 2. Giveaway entry toggle + automatic coin reward payout
    gw_id, _ = await svc.create_giveaway(
        guild_id=1, channel_id=2, host_id=9, prize="vip", duration_minutes=1, coin_reward=250
    )
    joined, count = await comm_repo.toggle_giveaway_entry(gw_id, 5)
    assert (joined, count) == (True, 1)
    ended = await svc.finalize_due_giveaways(now=datetime.now(UTC) + timedelta(minutes=5))
    assert len(ended) == 1
    assert ended[0].winner_ids == [5]
    assert (await econ_repo.get_wallet(5)).wallet_balance == BIRTHDAY_COIN_GIFT + 250

    # 3. Poll single-choice vote switching + finalize
    poll_id, _ = await svc.create_poll(
        guild_id=1, channel_id=2, author_id=9, question="café?", options=["sim", "não"], duration_minutes=1
    )
    t1 = await comm_repo.vote_poll(poll_id, 5, 0, multi_select=False)
    assert t1 == {0: 1}
    t2 = await comm_repo.vote_poll(poll_id, 5, 1, multi_select=False)
    assert t2 == {1: 1}
    p_ended = await svc.finalize_due_polls(now=datetime.now(UTC) + timedelta(minutes=5))
    assert len(p_ended) == 1
    assert p_ended[0].total_votes == 1

    # 4. Starboard highlight unlocks starboard_star achievement
    await svc.record_starboard_highlight(
        source_message_id=999,
        guild_id=1,
        source_channel_id=2,
        author_id=5,
        starboard_message_id=1000,
        star_count=3,
        is_new=True,
    )
    await event_bus.dispatch_due_outbox()
    assert [a.achievement_id for a in await user_repo.get_achievements(5)] == ["starboard_star"]
