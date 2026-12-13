from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator


class Settings(BaseModel):
    """Typed runtime settings loaded from environment variables."""

    discord_token: str = Field(min_length=1)
    primary_guild_id: int | None = None
    sync_commands_on_startup: str = "true"
    database_url: str | None = None
    db_path: Path = Path("data/kurumi.db")
    log_level: str = "INFO"

    @field_validator("log_level")
    @classmethod
    def _normalize_log_level(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            return "INFO"
        return normalized


def load_settings(env: dict[str, str] | None = None) -> Settings:
    """Load and validate Settings from .env / os.environ."""
    if env is None:
        load_dotenv()
        source = dict(os.environ)
    else:
        source = env

    raw_token = (source.get("DISCORD_TOKEN") or "").strip()
    if not raw_token:
        raise RuntimeError(
            "DISCORD_TOKEN não encontrado. Crie um arquivo .env baseado em .env.example."
        )

    raw_guild = (source.get("PRIMARY_GUILD_ID") or "").strip()
    primary_guild_id: int | None = None
    if raw_guild and raw_guild.isascii() and raw_guild.isdigit():
        parsed = int(raw_guild)
        if parsed > 0:
            primary_guild_id = parsed

    raw_db_url = (source.get("DATABASE_URL") or "").strip() or None

    return Settings(
        discord_token=raw_token,
        primary_guild_id=primary_guild_id,
        sync_commands_on_startup=(source.get("SYNC_COMMANDS_ON_STARTUP") or "true").strip(),
        database_url=raw_db_url,
        db_path=Path((source.get("DB_PATH") or "data/kurumi.db").strip()),
        log_level=(source.get("LOG_LEVEL") or "INFO").strip(),
    )
