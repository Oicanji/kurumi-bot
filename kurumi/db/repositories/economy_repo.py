from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from kurumi.core.errors import InsufficientFundsError, ValidationError
from kurumi.db.interfaces import DatabaseProtocol


@dataclass(slots=True)
class Wallet:
    user_id: int
    wallet_balance: int = 0
    bank_balance: int = 0
    bank_capacity: int = 5000

    @property
    def net_worth(self) -> int:
        return self.wallet_balance + self.bank_balance


@dataclass(slots=True)
class InventoryItem:
    user_id: int
    item_id: str
    quantity: int


@dataclass(slots=True)
class ShopListing:
    listing_id: str
    item_id: str | None
    name: str
    description: str
    reward_type: str
    reward_ref: str
    price: int
    stock: int | None
    enabled: bool = True
    sort_order: int = 100


class EconomyRepository:
    """Repository for wallets, immutable economy_ledger, user_inventory, and shop_listings."""

    def __init__(self, db: DatabaseProtocol) -> None:
        self._db = db

    async def ensure_wallet_in_tx(self, conn: Any, user_id: int) -> None:
        uid = int(user_id)
        await conn.execute("INSERT OR IGNORE INTO users (user_id) VALUES (?)", (uid,))
        await conn.execute("INSERT OR IGNORE INTO wallets (user_id) VALUES (?)", (uid,))

    async def get_wallet(self, user_id: int) -> Wallet:
        uid = int(user_id)
        async with self._db.conn.execute(
            """
            SELECT user_id, wallet_balance, bank_balance, bank_capacity
            FROM wallets
            WHERE user_id = ?
            """,
            (uid,),
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return Wallet(user_id=uid)
        return Wallet(
            user_id=int(row["user_id"]),
            wallet_balance=int(row["wallet_balance"]),
            bank_balance=int(row["bank_balance"]),
            bank_capacity=int(row["bank_capacity"]),
        )

    async def _record_ledger_in_tx(
        self,
        conn: Any,
        *,
        user_id: int,
        currency: str,
        delta: int,
        balance_after: int,
        source: str,
        reference_id: str | None = None,
    ) -> None:
        await conn.execute(
            """
            INSERT INTO economy_ledger (user_id, currency, delta, balance_after, source, reference_id)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (int(user_id), currency, int(delta), int(balance_after), source, reference_id),
        )

    async def credit_wallet_in_tx(
        self,
        conn: Any,
        user_id: int,
        amount: int,
        *,
        source: str,
        reference_id: str | None = None,
    ) -> int:
        if amount <= 0:
            raise ValidationError("a quantia deve ser maior que zero.")
        uid = int(user_id)
        await self.ensure_wallet_in_tx(conn, uid)
        await conn.execute(
            """
            UPDATE wallets
            SET wallet_balance = wallet_balance + ?,
                updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            WHERE user_id = ?
            """,
            (int(amount), uid),
        )
        async with conn.execute(
            "SELECT wallet_balance FROM wallets WHERE user_id = ?", (uid,)
        ) as cur:
            row = await cur.fetchone()
            assert row is not None
            new_balance = int(row["wallet_balance"])
        await self._record_ledger_in_tx(
            conn,
            user_id=uid,
            currency="wallet",
            delta=int(amount),
            balance_after=new_balance,
            source=source,
            reference_id=reference_id,
        )
        return new_balance

    async def debit_wallet_in_tx(
        self,
        conn: Any,
        user_id: int,
        amount: int,
        *,
        source: str,
        reference_id: str | None = None,
    ) -> int:
        if amount <= 0:
            raise ValidationError("a quantia deve ser maior que zero.")
        uid = int(user_id)
        await self.ensure_wallet_in_tx(conn, uid)
        cur = await conn.execute(
            """
            UPDATE wallets
            SET wallet_balance = wallet_balance - ?,
                updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            WHERE user_id = ? AND wallet_balance >= ?
            """,
            (int(amount), uid, int(amount)),
        )
        if cur.rowcount != 1:
            raise InsufficientFundsError("você não possui moedas suficientes na carteira.")
        async with conn.execute(
            "SELECT wallet_balance FROM wallets WHERE user_id = ?", (uid,)
        ) as c2:
            row = await c2.fetchone()
            assert row is not None
            new_balance = int(row["wallet_balance"])
        await self._record_ledger_in_tx(
            conn,
            user_id=uid,
            currency="wallet",
            delta=-int(amount),
            balance_after=new_balance,
            source=source,
            reference_id=reference_id,
        )
        return new_balance

    async def deposit_in_tx(
        self, conn: Any, user_id: int, amount: int
    ) -> Wallet:
        if amount <= 0:
            raise ValidationError("a quantia para depósito deve ser maior que zero.")
        uid = int(user_id)
        await self.ensure_wallet_in_tx(conn, uid)
        cur = await conn.execute(
            """
            UPDATE wallets
            SET wallet_balance = wallet_balance - ?,
                bank_balance = bank_balance + ?,
                updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            WHERE user_id = ?
              AND wallet_balance >= ?
              AND (bank_balance + ?) <= bank_capacity
            """,
            (int(amount), int(amount), uid, int(amount), int(amount)),
        )
        if cur.rowcount != 1:
            raise InsufficientFundsError(
                "saldo insuficiente na carteira ou capacidade do banco excedida."
            )
        async with conn.execute(
            "SELECT wallet_balance, bank_balance, bank_capacity FROM wallets WHERE user_id = ?",
            (uid,),
        ) as c2:
            row = await c2.fetchone()
            assert row is not None
            w = Wallet(
                user_id=uid,
                wallet_balance=int(row["wallet_balance"]),
                bank_balance=int(row["bank_balance"]),
                bank_capacity=int(row["bank_capacity"]),
            )
        await self._record_ledger_in_tx(
            conn, user_id=uid, currency="wallet", delta=-amount, balance_after=w.wallet_balance, source="deposit"
        )
        await self._record_ledger_in_tx(
            conn, user_id=uid, currency="bank", delta=amount, balance_after=w.bank_balance, source="deposit"
        )
        return w

    async def withdraw_in_tx(
        self, conn: Any, user_id: int, amount: int
    ) -> Wallet:
        if amount <= 0:
            raise ValidationError("a quantia para saque deve ser maior que zero.")
        uid = int(user_id)
        await self.ensure_wallet_in_tx(conn, uid)
        cur = await conn.execute(
            """
            UPDATE wallets
            SET bank_balance = bank_balance - ?,
                wallet_balance = wallet_balance + ?,
                updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            WHERE user_id = ? AND bank_balance >= ?
            """,
            (int(amount), int(amount), uid, int(amount)),
        )
        if cur.rowcount != 1:
            raise InsufficientFundsError("você não possui moedas suficientes no banco.")
        async with conn.execute(
            "SELECT wallet_balance, bank_balance, bank_capacity FROM wallets WHERE user_id = ?",
            (uid,),
        ) as c2:
            row = await c2.fetchone()
            assert row is not None
            w = Wallet(
                user_id=uid,
                wallet_balance=int(row["wallet_balance"]),
                bank_balance=int(row["bank_balance"]),
                bank_capacity=int(row["bank_capacity"]),
            )
        await self._record_ledger_in_tx(
            conn, user_id=uid, currency="bank", delta=-amount, balance_after=w.bank_balance, source="withdraw"
        )
        await self._record_ledger_in_tx(
            conn, user_id=uid, currency="wallet", delta=amount, balance_after=w.wallet_balance, source="withdraw"
        )
        return w

    async def expand_bank_capacity_in_tx(
        self, conn: Any, user_id: int, extra_capacity: int
    ) -> int:
        uid = int(user_id)
        await self.ensure_wallet_in_tx(conn, uid)
        await conn.execute(
            """
            UPDATE wallets
            SET bank_capacity = bank_capacity + ?,
                updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            WHERE user_id = ?
            """,
            (int(extra_capacity), uid),
        )
        async with conn.execute(
            "SELECT bank_capacity FROM wallets WHERE user_id = ?", (uid,)
        ) as cur:
            row = await cur.fetchone()
            assert row is not None
            return int(row["bank_capacity"])

    async def get_wealth_leaderboard(self, *, limit: int = 10) -> list[Wallet]:
        async with self._db.conn.execute(
            """
            SELECT user_id, wallet_balance, bank_balance, bank_capacity
            FROM wallets
            WHERE (wallet_balance + bank_balance) > 0
            ORDER BY (wallet_balance + bank_balance) DESC, updated_at ASC
            LIMIT ?
            """,
            (max(1, int(limit)),),
        ) as cur:
            rows = await cur.fetchall()
        return [
            Wallet(
                user_id=int(r["user_id"]),
                wallet_balance=int(r["wallet_balance"]),
                bank_balance=int(r["bank_balance"]),
                bank_capacity=int(r["bank_capacity"]),
            )
            for r in rows
        ]

    async def get_inventory(self, user_id: int) -> list[InventoryItem]:
        async with self._db.conn.execute(
            """
            SELECT user_id, item_id, quantity
            FROM user_inventory
            WHERE user_id = ?
            ORDER BY item_id ASC
            """,
            (int(user_id),),
        ) as cur:
            rows = await cur.fetchall()
        return [
            InventoryItem(
                user_id=int(r["user_id"]),
                item_id=str(r["item_id"]),
                quantity=int(r["quantity"]),
            )
            for r in rows
        ]

    async def add_item_in_tx(
        self, conn: Any, user_id: int, item_id: str, quantity: int = 1
    ) -> None:
        if quantity <= 0:
            raise ValidationError("quantidade deve ser maior que zero.")
        uid = int(user_id)
        await self.ensure_wallet_in_tx(conn, uid)
        await conn.execute(
            """
            INSERT INTO user_inventory (user_id, item_id, quantity)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id, item_id) DO UPDATE SET
                quantity = user_inventory.quantity + excluded.quantity
            """,
            (uid, item_id, int(quantity)),
        )

    async def consume_item_in_tx(
        self, conn: Any, user_id: int, item_id: str, quantity: int = 1
    ) -> bool:
        if quantity <= 0:
            raise ValidationError("quantidade deve ser maior que zero.")
        uid = int(user_id)
        async with conn.execute(
            "SELECT quantity FROM user_inventory WHERE user_id = ? AND item_id = ?",
            (uid, item_id),
        ) as cur:
            row = await cur.fetchone()
        if row is None or int(row["quantity"]) < quantity:
            return False

        remaining = int(row["quantity"]) - quantity
        if remaining == 0:
            await conn.execute(
                "DELETE FROM user_inventory WHERE user_id = ? AND item_id = ?",
                (uid, item_id),
            )
        else:
            await conn.execute(
                "UPDATE user_inventory SET quantity = ? WHERE user_id = ? AND item_id = ?",
                (remaining, uid, item_id),
            )
        return True
