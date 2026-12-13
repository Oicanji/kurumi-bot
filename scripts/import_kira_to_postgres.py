from __future__ import annotations

import argparse
import asyncio
import sqlite3
from pathlib import Path

from kurumi.db.migrator import Migrator
from kurumi.db.pg_engine import PostgresDatabase
from kurumi.services.leveling_service import xp_for_next_level


def _compute_total_xp(level: int, current_xp: int) -> int:
    total = max(0, int(current_xp))
    for lvl in range(max(0, int(level))):
        total += xp_for_next_level(lvl)
    return total


async def import_kira_db(
    *,
    kira_db_path: Path,
    guild_id: int,
    database_url: str,
) -> tuple[int, int, int]:
    """Import user_profiles, user_xp, and user_badges from a Kira bot.db snapshot into PostgreSQL."""
    src = sqlite3.connect(kira_db_path)
    src.row_factory = sqlite3.Row
    try:
        profiles = src.execute(
            "SELECT user_id, bio, accent_color, banner_url FROM user_profiles WHERE guild_id = ?",
            (guild_id,),
        ).fetchall()
        xp_rows = src.execute(
            "SELECT user_id, xp, level, messages FROM user_xp WHERE guild_id = ?",
            (guild_id,),
        ).fetchall()
        badges = src.execute(
            "SELECT user_id, name, granted_by FROM user_badges WHERE guild_id = ?",
            (guild_id,),
        ).fetchall()
    finally:
        src.close()

    pg = PostgresDatabase(database_url)
    await pg.connect()
    try:
        migrator = Migrator(pg)
        await migrator.apply_pending()

        async with pg.transaction() as conn:
            for row in profiles:
                uid = int(row["user_id"])
                await conn.execute(
                    """
                    INSERT INTO users (user_id, bio, accent_color, banner_url)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(user_id) DO UPDATE SET
                        bio = excluded.bio,
                        accent_color = excluded.accent_color,
                        banner_url = excluded.banner_url
                    """,
                    (uid, str(row["bio"] or ""), str(row["accent_color"] or ""), str(row["banner_url"] or "")),
                )

            for row in xp_rows:
                uid = int(row["user_id"])
                lvl = int(row["level"])
                xp = int(row["xp"])
                msgs = int(row["messages"])
                total_xp = _compute_total_xp(lvl, xp)
                await conn.execute("INSERT OR IGNORE INTO users (user_id) VALUES (?)", (uid,))
                await conn.execute(
                    """
                    INSERT INTO user_progression (user_id, level, xp, total_xp, messages_count)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(user_id) DO UPDATE SET
                        level = GREATEST(user_progression.level, excluded.level),
                        xp = CASE WHEN excluded.level > user_progression.level THEN excluded.xp ELSE GREATEST(user_progression.xp, excluded.xp) END,
                        total_xp = GREATEST(user_progression.total_xp, excluded.total_xp),
                        messages_count = GREATEST(user_progression.messages_count, excluded.messages_count)
                    """,
                    (uid, lvl, xp, total_xp, msgs),
                )

            for row in badges:
                uid = int(row["user_id"])
                await conn.execute("INSERT OR IGNORE INTO users (user_id) VALUES (?)", (uid,))
                await conn.execute(
                    """
                    INSERT OR IGNORE INTO user_badges (user_id, name, granted_by)
                    VALUES (?, ?, ?)
                    """,
                    (uid, str(row["name"]), int(row["granted_by"])),
                )

        return len(profiles), len(xp_rows), len(badges)
    finally:
        await pg.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Import Kira bot.db profiles/XP/badges into shared PostgreSQL.")
    parser.add_argument("--kira-db", required=True, type=Path, help="Path to Kira bot.db snapshot")
    parser.add_argument("--guild-id", required=True, type=int, help="Discord server (guild) ID")
    parser.add_argument("--database-url", required=True, help="PostgreSQL connection string")
    args = parser.parse_args()

    p_cnt, x_cnt, b_cnt = asyncio.run(
        import_kira_db(
            kira_db_path=args.kira_db,
            guild_id=args.guild_id,
            database_url=args.database_url,
        )
    )
    print(f"Imported {p_cnt} profile(s), {x_cnt} xp record(s), and {b_cnt} badge(s).")


if __name__ == "__main__":
    main()
