from __future__ import annotations

import discord

from kurumi.db.interfaces import GuildSettingsRepositoryProtocol


async def is_staff_member(
    guild_repo: GuildSettingsRepositoryProtocol,
    guild: discord.Guild | None,
    member: object,
    *,
    native_perm: str | None = None,
    allow_owner: bool = True,
) -> bool:
    """Check whether a member is guild owner, administrator, holds native_perm, or has a configured staff role."""
    if guild is None or not isinstance(member, discord.Member):
        return False

    if allow_owner and member.id == guild.owner_id:
        return True

    perms = member.guild_permissions
    if perms.administrator:
        return True

    if native_perm and getattr(perms, native_perm, False):
        return True

    settings = await guild_repo.get(guild.id)
    if not settings.staff_role_ids:
        return False
    staff_set = set(settings.staff_role_ids)
    return any(role.id in staff_set for role in member.roles)
