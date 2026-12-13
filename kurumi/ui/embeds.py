from __future__ import annotations

import re
from datetime import UTC, datetime

import discord

KURUMI_PRIMARY = 0xD64550   # Crimson rose
KURUMI_SUCCESS = 0x57F287
KURUMI_WARNING = 0xFEE75C
KURUMI_ERROR = 0xED4245
KURUMI_NEUTRAL = 0x2B2D31

HEX_COLOR_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")


def normalize_hex_color(value: str | None) -> str | None:
    """Validate and normalize a hex color to '#RRGGBB'. Returns '' if empty, None if invalid."""
    if not value or not value.strip():
        return ""
    match = HEX_COLOR_RE.match(value.strip())
    if not match:
        return None
    return f"#{match.group(1).upper()}"


def parse_hex_color(value: str | None, *, default: int = KURUMI_PRIMARY) -> int | None:
    """Convert hex color string to int, returning default if empty or None if invalid."""
    if not value or not value.strip():
        return default
    match = HEX_COLOR_RE.match(value.strip())
    if not match:
        return None
    return int(match.group(1), 16)


def make_embed(
    description: str,
    *,
    title: str | None = None,
    color: int = KURUMI_PRIMARY,
    footer: str | None = None,
    timestamp: bool = False,
) -> discord.Embed:
    embed = discord.Embed(
        title=title,
        description=description,
        color=color,
        timestamp=datetime.now(UTC) if timestamp else None,
    )
    if footer:
        embed.set_footer(text=footer)
    return embed


def info_embed(description: str, *, title: str | None = None, footer: str | None = None) -> discord.Embed:
    return make_embed(description, title=title, color=KURUMI_PRIMARY, footer=footer)


def success_embed(description: str, *, title: str | None = None, footer: str | None = None) -> discord.Embed:
    return make_embed(description, title=title, color=KURUMI_SUCCESS, footer=footer)


def warning_embed(description: str, *, title: str | None = None, footer: str | None = None) -> discord.Embed:
    return make_embed(description, title=title, color=KURUMI_WARNING, footer=footer)


def error_embed(description: str, *, title: str | None = None, footer: str | None = None) -> discord.Embed:
    return make_embed(description, title=title, color=KURUMI_ERROR, footer=footer)
