from __future__ import annotations

import logging
import os

import discord
from discord import app_commands

logger = logging.getLogger("kurumi.sync")

_TRUE_ENV_VALUES = frozenset({"1", "true", "yes", "on"})
_FALSE_ENV_VALUES = frozenset({"0", "false", "no", "off"})


def parse_sync_config(
    env: dict[str, str] | None = None,
) -> tuple[bool, int | None, bool, bool]:
    """Parse SYNC_COMMANDS_ON_STARTUP and PRIMARY_GUILD_ID safely.

    Returns (enabled, guild_id, invalid_enabled, invalid_guild_id).
    Never falls back to global sync when an invalid guild ID is supplied.
    """
    source = os.environ if env is None else env
    raw_enabled = (source.get("SYNC_COMMANDS_ON_STARTUP") or "").strip().lower()
    if not raw_enabled or raw_enabled in _TRUE_ENV_VALUES:
        enabled = True
        invalid_enabled = False
    elif raw_enabled in _FALSE_ENV_VALUES:
        enabled = False
        invalid_enabled = False
    else:
        enabled = False
        invalid_enabled = True

    raw_guild = (source.get("PRIMARY_GUILD_ID") or "").strip()
    if not raw_guild:
        return enabled, None, invalid_enabled, False

    if not (raw_guild.isascii() and raw_guild.isdigit()):
        return enabled, None, invalid_enabled, True

    guild_id = int(raw_guild)
    if guild_id <= 0:
        return enabled, None, invalid_enabled, True

    return enabled, guild_id, invalid_enabled, False


async def sync_command_tree(
    tree: app_commands.CommandTree,
    env: dict[str, str] | None = None,
) -> list[app_commands.AppCommand]:
    """Synchronize Discord slash commands according to safe environment configuration."""
    enabled, guild_id, invalid_enabled, invalid_guild_id = parse_sync_config(env)
    if invalid_enabled:
        logger.warning("SYNC_COMMANDS_ON_STARTUP inválido; sync ignorado por segurança.")
        return []

    if not enabled:
        logger.info("Sync automático de Slash Commands desativado.")
        return []

    if invalid_guild_id:
        logger.warning("PRIMARY_GUILD_ID inválido; sync ignorado para evitar fallback global.")
        return []

    if guild_id is not None:
        guild_obj = discord.Object(id=guild_id)
        global_cmds = list(tree.get_commands())
        tree.copy_global_to(guild=guild_obj)
        synced = await tree.sync(guild=guild_obj)
        # Clear any previously registered global commands on Discord so guild commands never duplicate
        tree.clear_commands(guild=None)
        await tree.sync()
        for cmd in global_cmds:
            tree.add_command(cmd)
        logger.info("Synced %d slash command(s) to guild %s (global commands cleared).", len(synced), guild_id)
        return synced

    synced = await tree.sync()
    logger.info("Synced %d slash command(s) globally.", len(synced))
    return synced
