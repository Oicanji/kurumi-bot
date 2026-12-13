from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

from discord import app_commands

from kurumi.core.bot import handle_app_command_error
from kurumi.core.errors import InsufficientFundsError
from kurumi.core.sync import parse_sync_config


def test_parse_sync_config_rejects_invalid_values_without_global_fallback() -> None:
    enabled, gid, inv_en, inv_gid = parse_sync_config(
        {"SYNC_COMMANDS_ON_STARTUP": "maybe", "PRIMARY_GUILD_ID": "123"}
    )
    assert enabled is False
    assert inv_en is True

    enabled2, gid2, inv_en2, inv_gid2 = parse_sync_config(
        {"SYNC_COMMANDS_ON_STARTUP": "true", "PRIMARY_GUILD_ID": "not-a-number"}
    )
    assert enabled2 is True
    assert gid2 is None
    assert inv_en2 is False
    assert inv_gid2 is True

    enabled3, gid3, inv_en3, inv_gid3 = parse_sync_config(
        {"SYNC_COMMANDS_ON_STARTUP": "true", "PRIMARY_GUILD_ID": "123456"}
    )
    assert (enabled3, gid3, inv_en3, inv_gid3) == (True, 123456, False, False)


async def test_global_error_handler_handles_domain_error() -> None:
    interaction = MagicMock()
    interaction.command = MagicMock(qualified_name="shop buy")
    interaction.guild_id = 1
    interaction.user = MagicMock(id=2)
    interaction.response.is_done.return_value = False
    interaction.response.send_message = AsyncMock()

    err = app_commands.CommandInvokeError(
        MagicMock(), InsufficientFundsError("saldo insuficiente.")
    )
    await handle_app_command_error(interaction, err)
    interaction.response.send_message.assert_awaited_once()
    embed = interaction.response.send_message.call_args.kwargs["embed"]
    assert embed.description == "saldo insuficiente."
