from __future__ import annotations

import logging
import tempfile
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from kurumi.ui.embeds import error_embed, info_embed, success_embed

if TYPE_CHECKING:
    from kurumi.core.bot import KurumiBot

logger = logging.getLogger("kurumi.cogs.admin")


class Admin(commands.Cog):
    """Operational commands: /ping and /admin (config, status, backup, sync)."""

    admin = app_commands.Group(
        name="admin",
        description="comandos administrativos e operacionais da kurumi.",
        default_permissions=discord.Permissions(administrator=True),
        guild_only=True,
    )

    def __init__(self, bot: KurumiBot) -> None:
        self.bot = bot

    @app_commands.command(name="ping", description="verifica a latência da kurumi.")
    async def ping(self, interaction: discord.Interaction) -> None:
        latency_ms = round(self.bot.latency * 1000)
        await interaction.response.send_message(
            embed=info_embed(f"latência atual · `{latency_ms}ms`", title="kurumi · ping"),
            ephemeral=True,
        )

    @admin.command(
        name="config",
        description="visualiza ou atualiza canais, cargo staff e flags de coexistência com a kira.",
    )
    @app_commands.describe(
        log_channel="canal de logs internos da kurumi",
        levelup_channel="canal de avisos de level-up",
        welcome_channel="canal de boas-vindas (só usado se welcome estiver ativado)",
        farewell_channel="canal de despedidas (só usado se farewell estiver ativado)",
        birthday_channel="canal de avisos de aniversário",
        starboard_channel="canal do mural starboard (⭐)",
        suggestions_channel="canal padrão de sugestões",
        chat_xp_enabled="ativa/desativa xp por mensagens na kurumi (padrão: true)",
        welcome_enabled="ativa/desativa boas-vindas na kurumi (padrão: false para não duplicar kira)",
        farewell_enabled="ativa/desativa despedidas na kurumi (padrão: false para não duplicar kira)",
    )
    async def admin_config(
        self,
        interaction: discord.Interaction,
        log_channel: discord.TextChannel | None = None,
        levelup_channel: discord.TextChannel | None = None,
        welcome_channel: discord.TextChannel | None = None,
        farewell_channel: discord.TextChannel | None = None,
        birthday_channel: discord.TextChannel | None = None,
        starboard_channel: discord.TextChannel | None = None,
        suggestions_channel: discord.TextChannel | None = None,
        chat_xp_enabled: bool | None = None,
        welcome_enabled: bool | None = None,
        farewell_enabled: bool | None = None,
    ) -> None:
        assert interaction.guild is not None
        any_update = any(
            v is not None
            for v in (
                log_channel,
                levelup_channel,
                welcome_channel,
                farewell_channel,
                birthday_channel,
                starboard_channel,
                suggestions_channel,
                chat_xp_enabled,
                welcome_enabled,
                farewell_enabled,
            )
        )

        if any_update:
            settings = await self.bot.guild_repo.upsert(
                interaction.guild.id,
                log_channel_id=log_channel.id if log_channel else None,
                levelup_channel_id=levelup_channel.id if levelup_channel else None,
                welcome_channel_id=welcome_channel.id if welcome_channel else None,
                farewell_channel_id=farewell_channel.id if farewell_channel else None,
                birthday_channel_id=birthday_channel.id if birthday_channel else None,
                starboard_channel_id=starboard_channel.id if starboard_channel else None,
                suggestions_channel_id=suggestions_channel.id if suggestions_channel else None,
                feature_chat_xp_enabled=chat_xp_enabled,
                feature_welcome_enabled=welcome_enabled,
                feature_farewell_enabled=farewell_enabled,
            )
            title = "kurumi · configuração atualizada"
        else:
            settings = await self.bot.guild_repo.get(interaction.guild.id)
            title = "kurumi · configuração atual"

        def fmt_ch(ch_id: int | None) -> str:
            return f"<#{ch_id}>" if ch_id else "`não definido`"

        def fmt_bool(val: bool) -> str:
            return "`ativado`" if val else "`desativado`"

        lines = [
            f"logs · {fmt_ch(settings.log_channel_id)}",
            f"level-up · {fmt_ch(settings.levelup_channel_id)}",
            f"boas-vindas · {fmt_ch(settings.welcome_channel_id)} ({fmt_bool(settings.feature_welcome_enabled)})",
            f"despedidas · {fmt_ch(settings.farewell_channel_id)} ({fmt_bool(settings.feature_farewell_enabled)})",
            f"aniversários · {fmt_ch(settings.birthday_channel_id)}",
            f"starboard · {fmt_ch(settings.starboard_channel_id)}",
            f"sugestões · {fmt_ch(settings.suggestions_channel_id)}",
            f"xp por chat · {fmt_bool(settings.feature_chat_xp_enabled)}",
        ]
        await interaction.response.send_message(
            embed=info_embed("\n".join(lines), title=title, footer=interaction.guild.name.lower()),
            ephemeral=True,
        )

    @admin.command(
        name="status",
        description="exibe saúde do banco de dados, migrações e fila de eventos duráveis.",
    )
    async def admin_status(self, interaction: discord.Interaction) -> None:
        latency_ms = round(self.bot.latency * 1000)
        schema_ver = await self.bot.migrator.get_current_version()
        outbox = await self.bot.event_repo.get_health_stats()

        lines = [
            f"latência · `{latency_ms}ms`",
            f"schema migration · `v{schema_ver:04d}`",
            f"outbox pendentes · `{outbox.pending}`",
            f"outbox concluídos · `{outbox.completed}`",
            f"outbox dead-letter · `{outbox.dead_letter}`",
        ]
        await interaction.response.send_message(
            embed=info_embed("\n".join(lines), title="kurumi · status operacional"),
            ephemeral=True,
        )

    @admin.command(
        name="backup",
        description="gera um backup verificado do sqlite e envia na sua dm (apenas dono do bot).",
    )
    async def admin_backup(self, interaction: discord.Interaction) -> None:
        if not await self.bot.is_owner(interaction.user):
            await interaction.response.send_message(
                embed=error_embed("acesso negado. apenas o dono da aplicação pode usar este comando."),
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        timestamp_str = datetime.now().strftime("%d/%m/%Y às %H:%M:%S")

        try:
            with tempfile.TemporaryDirectory(prefix="kurumi-backup-") as tmp_dir:
                snapshot_path = Path(tmp_dir) / "kurumi.db"
                await self.bot.db.create_verified_backup(snapshot_path, verify_exact_counts=True)
                with snapshot_path.open("rb") as fp:
                    file = discord.File(fp, filename="kurumi.db")
                    try:
                        await interaction.user.send(
                            content=f"backup verificado da kurumi (`kurumi.db`) gerado em **{timestamp_str}**.",
                            file=file,
                        )
                    finally:
                        file.close()
        except discord.Forbidden:
            await interaction.followup.send(
                embed=error_embed("não foi possível enviar na dm. verifique se suas dms estão abertas."),
                ephemeral=True,
            )
            return
        except Exception:
            logger.exception("Failed to create or send verified DB backup.")
            await interaction.followup.send(
                embed=error_embed("falha ao gerar ou enviar o backup verificado do banco de dados."),
                ephemeral=True,
            )
            return

        await interaction.followup.send(
            embed=success_embed(f"backup verificado enviado na sua dm ({timestamp_str})."),
            ephemeral=True,
        )

    @admin.command(
        name="sync",
        description="sincroniza os slash commands manualmente (apenas dono do bot).",
    )
    @app_commands.choices(
        escopo=[
            app_commands.Choice(name="servidor", value="servidor"),
            app_commands.Choice(name="global", value="global"),
        ]
    )
    async def admin_sync(
        self,
        interaction: discord.Interaction,
        escopo: app_commands.Choice[str] | None = None,
    ) -> None:
        if not await self.bot.is_owner(interaction.user):
            await interaction.response.send_message(
                embed=error_embed("acesso negado. apenas o dono da aplicação pode usar este comando."),
                ephemeral=True,
            )
            return

        scope = escopo.value if escopo is not None else "servidor"
        await interaction.response.defer(ephemeral=True)

        if scope == "servidor":
            assert interaction.guild is not None
            global_cmds = list(self.bot.tree.get_commands())
            self.bot.tree.copy_global_to(guild=interaction.guild)
            synced = await self.bot.tree.sync(guild=interaction.guild)
            self.bot.tree.clear_commands(guild=None)
            await self.bot.tree.sync()
            for cmd in global_cmds:
                self.bot.tree.add_command(cmd)
            label = f"servidor `{interaction.guild.name.lower()}` (globais limpos)"
        else:
            if interaction.guild is not None:
                self.bot.tree.clear_commands(guild=interaction.guild)
                await self.bot.tree.sync(guild=interaction.guild)
            synced = await self.bot.tree.sync()
            label = "escopo `global` (comandos do servidor limpos)"

        await interaction.followup.send(
            embed=success_embed(f"`{len(synced)}` comando(s) sincronizado(s) em {label}."),
            ephemeral=True,
        )


async def setup(bot: KurumiBot) -> None:
    await bot.add_cog(Admin(bot))
