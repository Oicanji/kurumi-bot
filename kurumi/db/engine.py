from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import aiosqlite


class Database:
    """Async SQLite connection manager with WAL mode, foreign keys, BEGIN IMMEDIATE transactions, and verified backups."""

    dialect = "sqlite"

    def __init__(self, db_path: str | Path = "data/kurumi.db") -> None:
        self.db_path = Path(db_path)
        self._conn: aiosqlite.Connection | None = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database connection is not initialized. Call connect() first.")
        return self._conn

    async def connect(self) -> None:
        """Open SQLite connection and configure production pragmas."""
        if self._conn is not None:
            return

        if str(self.db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)

        conn = await aiosqlite.connect(self.db_path, isolation_level=None)
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA foreign_keys = ON")
        await conn.execute("PRAGMA busy_timeout = 5000")
        if str(self.db_path) != ":memory:":
            await conn.execute("PRAGMA journal_mode = WAL")
            await conn.execute("PRAGMA synchronous = NORMAL")
        self._conn = conn

    async def close(self) -> None:
        """Close the active SQLite connection."""
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[aiosqlite.Connection]:
        """Run an atomic SQLite transaction using BEGIN IMMEDIATE.

        Supports nested calls safely via SAVEPOINT when already inside a transaction.
        Never await Discord HTTP calls inside this context manager.
        """
        conn = self.conn
        if conn.in_transaction:
            await conn.execute("SAVEPOINT kurumi_nested_tx")
            try:
                yield conn
            except Exception:
                await conn.execute("ROLLBACK TO SAVEPOINT kurumi_nested_tx")
                await conn.execute("RELEASE SAVEPOINT kurumi_nested_tx")
                raise
            else:
                await conn.execute("RELEASE SAVEPOINT kurumi_nested_tx")
            return

        await conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except Exception:
            if conn.in_transaction:
                await conn.execute("ROLLBACK")
            raise
        else:
            if conn.in_transaction:
                await conn.execute("COMMIT")

    async def _collect_snapshot_stats(
        self, conn: aiosqlite.Connection
    ) -> tuple[set[str], dict[str, int]]:
        async with conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ) as cursor:
            tables = {str(row[0]) for row in await cursor.fetchall()}

        row_counts: dict[str, int] = {}
        for table in sorted(tables):
            escaped = table.replace('"', '""')
            async with conn.execute(f'SELECT COUNT(*) FROM "{escaped}"') as cursor:
                row = await cursor.fetchone()
                row_counts[table] = int(row[0]) if row else 0

        return tables, row_counts

    async def create_verified_backup(
        self,
        dest_path: str | Path,
        *,
        verify_exact_counts: bool = False,
    ) -> Path:
        """Create and verify a consistent SQLite snapshot using the Online Backup API."""
        conn = self.conn
        target_path = Path(dest_path)
        if target_path.exists():
            raise FileExistsError(f"Backup file already exists: {target_path.name}")

        target_path.parent.mkdir(parents=True, exist_ok=True)
        orig_tables, orig_counts = await self._collect_snapshot_stats(conn)

        created_file = False
        backup_conn: aiosqlite.Connection | None = None
        try:
            backup_conn = await aiosqlite.connect(target_path)
            created_file = True
            await conn.backup(backup_conn)

            async with backup_conn.execute("PRAGMA integrity_check") as cursor:
                integrity_rows = list(await cursor.fetchall())
            if len(integrity_rows) != 1 or str(integrity_rows[0][0]).lower() != "ok":
                raise RuntimeError("Backup failed PRAGMA integrity_check.")

            bk_tables, bk_counts = await self._collect_snapshot_stats(backup_conn)
            if not orig_tables.issubset(bk_tables):
                raise RuntimeError("Backup is missing one or more expected tables.")

            for table in orig_tables:
                if bk_counts.get(table, -1) < 0:
                    raise RuntimeError(f"Backup failed to read table '{table}'.")
                if verify_exact_counts and bk_counts.get(table) != orig_counts.get(table):
                    raise RuntimeError(f"Backup row count mismatch on table '{table}'.")

            await backup_conn.close()
            backup_conn = None
            return target_path
        except Exception:
            if backup_conn is not None:
                await backup_conn.close()
            if created_file and target_path.exists():
                with suppress(OSError):
                    target_path.unlink()
            raise
