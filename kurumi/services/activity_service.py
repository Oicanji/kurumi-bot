from __future__ import annotations

import random
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from kurumi.core.cache import CooldownManager
from kurumi.core.errors import (
    CooldownActiveError,
    InsufficientFundsError,
    ResourceNotFoundError,
    ValidationError,
)
from kurumi.core.events import DomainEvent, EventBusProtocol
from kurumi.core.locks import LockManager
from kurumi.data.loader import CatalogRegistry, JobDef, RecipeDef, ZoneDef
from kurumi.db.interfaces import DatabaseProtocol
from kurumi.db.repositories.activity_repo import (
    ActivityRepository,
    LotteryRoundRecord,
)
from kurumi.db.repositories.economy_repo import EconomyRepository
from kurumi.db.repositories.user_repo import UserRepository

WORK_COOLDOWN_MINUTES = 30
GATHER_COOLDOWN_SECONDS = 120.0
LOTTERY_TICKET_PRICE = 200
LOTTERY_DURATION_HOURS = 24


@dataclass(slots=True)
class ShiftResult:
    job: JobDef
    won: bool
    coins_earned: int
    job_level: int
    shift_chain: int
    shifts_total: int


@dataclass(slots=True)
class GatherResult:
    zone: ZoneDef
    item_id: str
    item_name: str
    quantity: int


@dataclass(slots=True)
class CraftResult:
    recipe: RecipeDef
    output_name: str


@dataclass(slots=True)
class LotteryDrawResult:
    round_record: LotteryRoundRecord
    winner_id: int | None
    total_tickets: int


class ActivityService:
    """Active economy engine: professions, gathering zones, crafting, safe 2-step trades, and lottery."""

    def __init__(
        self,
        db: DatabaseProtocol,
        user_repo: UserRepository,
        economy_repo: EconomyRepository,
        activity_repo: ActivityRepository,
        catalogs: CatalogRegistry,
        event_bus: EventBusProtocol,
        locks: LockManager,
        *,
        gather_cooldown_seconds: float = GATHER_COOLDOWN_SECONDS,
    ) -> None:
        self._db = db
        self._user_repo = user_repo
        self._economy_repo = economy_repo
        self._activity_repo = activity_repo
        self._catalogs = catalogs
        self._event_bus = event_bus
        self._locks = locks
        self._gather_cooldowns: CooldownManager[tuple[int, str]] = CooldownManager(
            cooldown_seconds=gather_cooldown_seconds, maxsize=10000
        )

    # --- Professions ---
    async def apply_job(self, user_id: int, job_id: str) -> JobDef:
        job = self._catalogs.jobs.get(job_id.strip().lower())
        if job is None:
            raise ResourceNotFoundError(f"profissão `{job_id}` não encontrada.")
        prog = await self._user_repo.get_progression(user_id)
        if prog.level < job.min_level:
            raise ValidationError(
                f"você precisa ser pelo menos **nível {job.min_level}** para trabalhar como `{job.name}`."
            )
        await self._activity_repo.set_job(user_id, job.job_id)
        return job

    async def check_work_ready(
        self, user_id: int, *, now: datetime | None = None
    ) -> tuple[JobDef, int]:
        prof = await self._activity_repo.get_profession(user_id)
        if prof is None:
            raise ResourceNotFoundError(
                "você ainda não tem uma profissão. use `/trabalhar escolher` primeiro!"
            )
        job = self._catalogs.jobs.get(prof.job_id)
        if job is None:
            raise ResourceNotFoundError("sua profissão atual não existe mais. escolha outra.")

        current = now or datetime.now(UTC)
        if prof.last_shift_at:
            last_dt = datetime.fromisoformat(prof.last_shift_at.replace("Z", "+00:00"))
            cd = timedelta(minutes=WORK_COOLDOWN_MINUTES)
            elapsed = current - last_dt
            if elapsed < cd:
                rem = (cd - elapsed).total_seconds()
                mins = max(1, int(rem // 60))
                raise CooldownActiveError(
                    rem, user_message=f"seu próximo turno estará disponível em `{mins} min`."
                )
        return job, prof.job_level

    async def complete_shift(
        self, user_id: int, *, won: bool, now: datetime | None = None
    ) -> ShiftResult:
        uid = int(user_id)
        current = now or datetime.now(UTC)
        now_iso = current.strftime("%Y-%m-%dT%H:%M:%S.%fZ")

        async with self._locks.acquire(f"user:{uid}"), self._db.transaction() as conn:
            job, _ = await self.check_work_ready(uid, now=current)
            prof = await self._activity_repo.get_profession(uid)
            assert prof is not None

            if won:
                new_chain = prof.shift_chain + 1
                chain_bonus = min(0.5, (new_chain - 1) * 0.05)
                level_bonus = (prof.job_level - 1) * 20
                pay = int((job.base_pay + level_bonus) * (1.0 + chain_bonus))
                xp_gain = job.xp_per_shift
            else:
                new_chain = 0
                pay = max(50, int(job.base_pay * 0.4))
                xp_gain = max(5, job.xp_per_shift // 2)

            new_xp = prof.job_xp + xp_gain
            new_lvl = prof.job_level
            while new_xp >= 100 * new_lvl:
                new_xp -= 100 * new_lvl
                new_lvl += 1

            new_total = prof.shifts_total + 1
            await self._activity_repo.update_shift_in_tx(
                conn,
                uid,
                job_level=new_lvl,
                job_xp=new_xp,
                shifts_total=new_total,
                shift_chain=new_chain,
                last_shift_at=now_iso,
            )
            await self._economy_repo.credit_wallet_in_tx(
                conn, uid, pay, source="work_shift", reference_id=f"{job.job_id}:{new_total}"
            )
            await self._event_bus.enqueue_in_tx(
                conn,
                DomainEvent(
                    event_type="economy.work_completed",
                    idempotency_key=f"work:{uid}:{new_total}",
                    payload={
                        "user_id": uid,
                        "job_id": job.job_id,
                        "won": won,
                        "shifts_total": new_total,
                    },
                    durable=True,
                ),
            )

        return ShiftResult(
            job=job,
            won=won,
            coins_earned=pay,
            job_level=new_lvl,
            shift_chain=new_chain,
            shifts_total=new_total,
        )

    # --- Gathering Zones ---
    async def gather(self, user_id: int, activity: str, zone_id: str | None = None) -> GatherResult:
        zones = self._catalogs.zones_for_activity(activity)
        if not zones:
            raise ValidationError("atividade de coleta inválida.")

        if zone_id:
            zone = self._catalogs.zones.get(zone_id.strip().lower())
            if zone is None or zone.activity != activity:
                raise ResourceNotFoundError(f"zona `{zone_id}` não encontrada para esta atividade.")
        else:
            zone = zones[0]

        uid = int(user_id)
        rem = self._gather_cooldowns.remaining((uid, activity))
        if rem > 0.0:
            raise CooldownActiveError(
                rem, user_message=f"aguarde `{int(rem)}s` antes de coletar novamente."
            )

        inv = {it.item_id: it.quantity for it in await self._economy_repo.get_inventory(uid)}
        if inv.get(zone.required_tool, 0) < 1:
            tool_meta = self._catalogs.items.get(zone.required_tool)
            tool_name = tool_meta.name if tool_meta else zone.required_tool
            raise ValidationError(
                f"você precisa de **{tool_name}** (`{zone.required_tool}`) no inventário para ir em `{zone.name}`."
            )

        weights = [d.weight for d in zone.drops]
        chosen = random.choices(zone.drops, weights=weights, k=1)[0]
        qty = random.randint(chosen.min_qty, chosen.max_qty)
        ref = uuid.uuid4().hex[:10]

        async with self._locks.acquire(f"user:{uid}"), self._db.transaction() as conn:
            await self._economy_repo.add_item_in_tx(conn, uid, chosen.item_id, qty)
            await self._event_bus.enqueue_in_tx(
                conn,
                DomainEvent(
                    event_type="economy.gathered",
                    idempotency_key=f"gather:{uid}:{activity}:{ref}",
                    payload={
                        "user_id": uid,
                        "activity": activity,
                        "zone_id": zone.zone_id,
                        "item_id": chosen.item_id,
                        "qty": qty,
                    },
                    durable=True,
                ),
            )

        self._gather_cooldowns.trigger((uid, activity))
        item_meta = self._catalogs.items.get(chosen.item_id)
        return GatherResult(
            zone=zone,
            item_id=chosen.item_id,
            item_name=item_meta.name if item_meta else chosen.item_id,
            quantity=qty,
        )

    # --- Crafting ---
    async def craft(self, user_id: int, recipe_id: str) -> CraftResult:
        recipe = self._catalogs.recipes.get(recipe_id.strip().lower())
        if recipe is None:
            raise ResourceNotFoundError(f"receita `{recipe_id}` não encontrada.")

        uid = int(user_id)
        ref = uuid.uuid4().hex[:10]
        async with self._locks.acquire(f"user:{uid}"), self._db.transaction() as conn:
            if recipe.coin_cost > 0:
                await self._economy_repo.debit_wallet_in_tx(
                    conn, uid, recipe.coin_cost, source="craft", reference_id=recipe.recipe_id
                )

            for ing_id, req_qty in recipe.ingredients.items():
                ok = await self._economy_repo.consume_item_in_tx(conn, uid, ing_id, req_qty)
                if not ok:
                    ing_meta = self._catalogs.items.get(ing_id)
                    ing_name = ing_meta.name if ing_meta else ing_id
                    raise ValidationError(
                        f"materiais insuficientes: você precisa de `{req_qty}x` **{ing_name}**."
                    )

            await self._economy_repo.add_item_in_tx(
                conn, uid, recipe.output_item_id, recipe.output_qty
            )
            await self._event_bus.enqueue_in_tx(
                conn,
                DomainEvent(
                    event_type="economy.crafted",
                    idempotency_key=f"craft:{uid}:{recipe.recipe_id}:{ref}",
                    payload={
                        "user_id": uid,
                        "recipe_id": recipe.recipe_id,
                        "qty": recipe.output_qty,
                    },
                    durable=True,
                ),
            )

        out_meta = self._catalogs.items.get(recipe.output_item_id)
        return CraftResult(
            recipe=recipe,
            output_name=out_meta.name if out_meta else recipe.output_item_id,
        )

    # --- Atomic 2-Step Safe Trade ---
    async def execute_trade(
        self,
        *,
        user_a: int,
        user_b: int,
        coins_a: int = 0,
        item_a: str | None = None,
        qty_a: int = 0,
        coins_b: int = 0,
        item_b: str | None = None,
        qty_b: int = 0,
    ) -> None:
        a, b = int(user_a), int(user_b)
        if a == b:
            raise ValidationError("você não pode trocar itens consigo mesmo.")
        if coins_a < 0 or coins_b < 0 or qty_a < 0 or qty_b < 0:
            raise ValidationError("valores da troca não podem ser negativos.")
        if coins_a == 0 and coins_b == 0 and not item_a and not item_b:
            raise ValidationError("a troca precisa incluir ao menos moedas ou um item.")

        first, second = (a, b) if a < b else (b, a)
        ref = uuid.uuid4().hex[:10]

        async with (
            self._locks.acquire(f"user:{first}"),
            self._locks.acquire(f"user:{second}"),
            self._db.transaction() as conn,
        ):
            if coins_a > 0:
                await self._economy_repo.debit_wallet_in_tx(
                    conn, a, coins_a, source="trade_out", reference_id=ref
                )
                await self._economy_repo.credit_wallet_in_tx(
                    conn, b, coins_a, source="trade_in", reference_id=ref
                )
            if coins_b > 0:
                await self._economy_repo.debit_wallet_in_tx(
                    conn, b, coins_b, source="trade_out", reference_id=ref
                )
                await self._economy_repo.credit_wallet_in_tx(
                    conn, a, coins_b, source="trade_in", reference_id=ref
                )

            if item_a and qty_a > 0:
                if not await self._economy_repo.consume_item_in_tx(conn, a, item_a, qty_a):
                    raise InsufficientFundsError("o ofertante não possui itens suficientes para a troca.")
                await self._economy_repo.add_item_in_tx(conn, b, item_a, qty_a)

            if item_b and qty_b > 0:
                if not await self._economy_repo.consume_item_in_tx(conn, b, item_b, qty_b):
                    raise InsufficientFundsError("o destinatário não possui itens suficientes para a troca.")
                await self._economy_repo.add_item_in_tx(conn, a, item_b, qty_b)

    # --- Server Lottery ---
    async def buy_lottery_tickets(
        self, guild_id: int, user_id: int, count: int, *, now: datetime | None = None
    ) -> tuple[int, int, int]:
        """Buy lottery tickets; returns (round_id, total_cost, new_pot)."""
        if count <= 0 or count > 50:
            raise ValidationError("compre entre 1 e 50 bilhetes por vez.")

        uid = int(user_id)
        current = now or datetime.now(UTC)
        async with self._locks.acquire(f"user:{uid}"), self._db.transaction() as conn:
            open_round = await self._activity_repo.get_open_lottery(guild_id)
            if open_round is None:
                ends_at = (current + timedelta(hours=LOTTERY_DURATION_HOURS)).strftime(
                    "%Y-%m-%dT%H:%M:%S.%fZ"
                )
                round_id = await self._activity_repo.create_lottery_in_tx(
                    conn, guild_id=guild_id, ticket_price=LOTTERY_TICKET_PRICE, ends_at=ends_at
                )
                ticket_price = LOTTERY_TICKET_PRICE
            else:
                round_id = open_round.id
                ticket_price = open_round.ticket_price

            total_cost = ticket_price * count
            await self._economy_repo.debit_wallet_in_tx(
                conn, uid, total_cost, source="lottery_ticket", reference_id=f"round:{round_id}"
            )
            new_pot = await self._activity_repo.add_lottery_tickets_in_tx(
                conn, round_id=round_id, user_id=uid, count=count, cost=total_cost
            )
        return round_id, total_cost, new_pot

    async def finalize_due_lotteries(
        self, *, now: datetime | None = None
    ) -> list[LotteryDrawResult]:
        now_iso = (now or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        due = await self._activity_repo.get_due_lotteries(now_iso)
        results: list[LotteryDrawResult] = []
        for rnd in due:
            entries = await self._activity_repo.get_lottery_tickets(rnd.id)
            total_tickets = sum(cnt for _, cnt in entries)
            winner_id: int | None = None
            if entries and total_tickets > 0:
                users = [u for u, _ in entries]
                weights = [c for _, c in entries]
                winner_id = random.choices(users, weights=weights, k=1)[0]

            async with self._db.transaction() as conn:
                closed = await self._activity_repo.close_lottery_in_tx(
                    conn, round_id=rnd.id, winner_id=winner_id
                )
                if not closed:
                    continue
                if winner_id is not None and rnd.pot > 0:
                    await self._economy_repo.credit_wallet_in_tx(
                        conn,
                        winner_id,
                        rnd.pot,
                        source="lottery_win",
                        reference_id=f"round:{rnd.id}",
                    )
                    await self._event_bus.enqueue_in_tx(
                        conn,
                        DomainEvent(
                            event_type="economy.lottery_won",
                            idempotency_key=f"lottery_win:{rnd.id}:{winner_id}",
                            payload={"user_id": winner_id, "round_id": rnd.id, "pot": rnd.pot},
                            durable=True,
                        ),
                    )
            results.append(
                LotteryDrawResult(
                    round_record=rnd, winner_id=winner_id, total_tickets=total_tickets
                )
            )
        return results
