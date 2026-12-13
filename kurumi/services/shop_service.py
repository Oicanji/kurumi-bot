from __future__ import annotations

import random
import uuid
from dataclasses import dataclass

from kurumi.core.errors import ResourceNotFoundError, ValidationError
from kurumi.core.events import DomainEvent, EventBusProtocol
from kurumi.core.locks import LockManager
from kurumi.data.loader import CatalogRegistry, ItemDef
from kurumi.db.interfaces import DatabaseProtocol
from kurumi.db.repositories.economy_repo import EconomyRepository
from kurumi.db.repositories.user_repo import UserRepository


@dataclass(slots=True)
class PurchaseResult:
    item: ItemDef
    quantity: int
    total_cost: int
    new_balance: int


@dataclass(slots=True)
class UseItemResult:
    item: ItemDef
    message: str


class ShopService:
    """Handles item catalog purchases and consumable item effects."""

    def __init__(
        self,
        db: DatabaseProtocol,
        user_repo: UserRepository,
        economy_repo: EconomyRepository,
        catalogs: CatalogRegistry,
        event_bus: EventBusProtocol,
        locks: LockManager,
    ) -> None:
        self._db = db
        self._user_repo = user_repo
        self._economy_repo = economy_repo
        self._catalogs = catalogs
        self._event_bus = event_bus
        self._locks = locks

    def list_items(self) -> list[ItemDef]:
        return [it for it in self._catalogs.items.values() if it.in_shop]

    def get_item(self, item_id: str) -> ItemDef | None:
        return self._catalogs.items.get(item_id.strip().lower())

    async def buy_item(self, user_id: int, item_id: str, quantity: int = 1) -> PurchaseResult:
        if quantity <= 0 or quantity > 99:
            raise ValidationError("informe uma quantidade entre 1 e 99.")

        item = self.get_item(item_id)
        if item is None or not item.in_shop:
            raise ResourceNotFoundError(f"item `{item_id}` não encontrado na loja.")

        uid = int(user_id)
        total_cost = item.price * quantity
        ref = uuid.uuid4().hex[:12]

        async with self._locks.acquire(f"user:{uid}"), self._db.transaction() as conn:
            new_balance = await self._economy_repo.debit_wallet_in_tx(
                conn,
                uid,
                total_cost,
                source="shop_buy",
                reference_id=f"{item.item_id}x{quantity}:{ref}",
            )
            await self._economy_repo.add_item_in_tx(conn, uid, item.item_id, quantity)
            await self._event_bus.enqueue_in_tx(
                conn,
                DomainEvent(
                    event_type="economy.item_purchased",
                    idempotency_key=f"shop_buy:{uid}:{item.item_id}:{ref}",
                    payload={
                        "user_id": uid,
                        "item_id": item.item_id,
                        "quantity": quantity,
                        "total_cost": total_cost,
                    },
                    durable=True,
                ),
            )

        return PurchaseResult(
            item=item,
            quantity=quantity,
            total_cost=total_cost,
            new_balance=new_balance,
        )

    async def use_item(self, user_id: int, item_id: str) -> UseItemResult:
        item = self.get_item(item_id)
        if item is None:
            raise ResourceNotFoundError(f"item `{item_id}` não encontrado.")
        if not item.usable:
            raise ValidationError(f"`{item.name}` é um item colecionável e não pode ser usado.")

        uid = int(user_id)
        async with self._locks.acquire(f"user:{uid}"), self._db.transaction() as conn:
            consumed = await self._economy_repo.consume_item_in_tx(conn, uid, item.item_id, 1)
            if not consumed:
                raise ResourceNotFoundError(f"você não possui `{item.name}` no inventário.")

            if item.effect == "expand_bank":
                extra = int(item.effect_value or 2500)
                new_cap = await self._economy_repo.expand_bank_capacity_in_tx(conn, uid, extra)
                msg = f"capacidade do banco aumentada em `+{extra:,}`! novo limite: `{new_cap:,}` moedas."
            elif item.effect == "coin_box":
                max_val = int(item.effect_value or 1200)
                prize = random.randint(250, max(250, max_val))
                new_bal = await self._economy_repo.credit_wallet_in_tx(
                    conn, uid, prize, source="item_coin_box", reference_id=item.item_id
                )
                msg = f"você abriu `{item.name}` e ganhou `+{prize:,}` moedas! saldo atual: `{new_bal:,}`."
            elif item.effect == "equip_title":
                title_text = str(item.effect_value or item.name).strip().lower()
                await self._user_repo.set_active_title_in_tx(conn, uid, title_text)
                msg = f"título `{title_text}` equipado no seu perfil!"
            else:
                msg = f"você usou `{item.name}`."

        return UseItemResult(item=item, message=msg)
