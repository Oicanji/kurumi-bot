from __future__ import annotations

import logging
import re
from pathlib import Path

from kurumi.db.interfaces import DatabaseProtocol

logger = logging.getLogger("kurumi.db.migrator")

MIGRATION_FILE_RE = re.compile(r"^(\d{4})_([a-z0-9_]+)\.sql$")
DEFAULT_MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
DEFAULT_PG_MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations_pg"


class Migrator:
    """Applies numbered SQL migrations idempotently and tracks them in schema_migrations."""

    def __init__(
        self,
        db: DatabaseProtocol,
        migrations_dir: Path | None = None,
    ) -> None:
        self._db = db
        if migrations_dir is not None:
            self._migrations_dir = migrations_dir
        elif getattr(db, "dialect", "sqlite") == "postgres":
            self._migrations_dir = DEFAULT_PG_MIGRATIONS_DIR
        else:
            self._migrations_dir = DEFAULT_MIGRATIONS_DIR

    async def _ensure_tracking_table(self) -> None:
        if getattr(self._db, "dialect", "sqlite") == "postgres":
            await self._db.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    applied_at TEXT NOT NULL DEFAULT to_char(NOW() AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"')
                )
                """
            )
        else:
            await self._db.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    applied_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
                )
                """
            )

    async def get_applied_versions(self) -> set[int]:
        await self._ensure_tracking_table()
        async with self._db.conn.execute("SELECT version FROM schema_migrations") as cursor:
            rows = await cursor.fetchall()
            return {int(row[0]) for row in rows}

    async def get_current_version(self) -> int:
        applied = await self.get_applied_versions()
        return max(applied) if applied else 0

    def discover_migrations(self) -> list[tuple[int, str, Path]]:
        if not self._migrations_dir.exists():
            return []

        discovered: list[tuple[int, str, Path]] = []
        seen_versions: set[int] = set()
        for path in sorted(self._migrations_dir.glob("*.sql")):
            match = MIGRATION_FILE_RE.match(path.name)
            if not match:
                raise ValueError(
                    f"Invalid migration filename '{path.name}'. Expected NNNN_name.sql."
                )
            version = int(match.group(1))
            name = match.group(2)
            if version in seen_versions:
                raise ValueError(f"Duplicate migration version: {version:04d}")
            seen_versions.add(version)
            discovered.append((version, name, path))

        discovered.sort(key=lambda item: item[0])
        return discovered

    async def apply_pending(self) -> list[int]:
        """Apply all unapplied migrations in ascending numeric order. Returns applied versions."""
        await self._ensure_tracking_table()
        applied = await self.get_applied_versions()
        newly_applied: list[int] = []

        for version, name, path in self.discover_migrations():
            if version in applied:
                continue

            sql = path.read_text(encoding="utf-8")
            statements = _split_sql_statements(sql)
            async with self._db.transaction() as conn:
                for stmt in statements:
                    await conn.execute(stmt)
                await conn.execute(
                    "INSERT INTO schema_migrations (version, name) VALUES (?, ?)",
                    (version, name),
                )
            newly_applied.append(version)
            logger.info("Applied migration %04d_%s", version, name)

        return newly_applied


def _split_sql_statements(sql: str) -> list[str]:
    """Split a migration script into individual SQL statements while stripping comment-only chunks."""
    statements: list[str] = []
    current: list[str] = []
    in_single = False
    in_double = False

    i = 0
    length = len(sql)
    while i < length:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < length else ""

        if not in_single and not in_double and ch == "-" and nxt == "-":
            while i < length and sql[i] != "\n":
                i += 1
            continue

        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double

        if ch == ";" and not in_single and not in_double:
            stmt = "".join(current).strip()
            if stmt:
                statements.append(stmt)
            current = []
        else:
            current.append(ch)
        i += 1

    trailing = "".join(current).strip()
    if trailing:
        statements.append(trailing)
    return statements
