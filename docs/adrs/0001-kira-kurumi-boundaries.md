# ADR-0001: Kira Helper Bot vs. Kurumi Responsibility Boundaries

- **Status:** Accepted
- **Date:** 2026-12-13

## Context

Both **Kira Helper Bot** and **Kurumi** may run simultaneously in the same Discord server. Without explicit boundaries, both bots would duplicate welcome/farewell messages, compete on chat XP, or collide on administrative slash command names.

## Decision

1. **Kira Helper Bot** remains untouched and retains ownership of server operations and moderation:
   - Moderation (`/warn`, `/warns`, `/unwarn`, `/timeout`, `/kick`, `/ban`, `/clear`, `/lock`, `/unlock`).
   - AutoMod (anti-invite, anti-flood, warn escalation) and Honeypot trap channel.
   - Support Tickets, Samurai Division Exam Tickets, and Server Rules panel.
2. **Kurumi** owns community engagement, entertainment, progression, economy, social, and pet systems:
   - Profiles, Unified XP/Leveling, Economy, Pets, Social/Roleplay, Minigames, Trivia, Birthdays, Giveaways, Suggestions, Starboard, and Polls.
3. **Overlap Guardrails in `guild_settings`:**
   - `feature_welcome_enabled` defaults to `0` (`False`) in Kurumi so Kira's `on_member_join` embed never double-posts.
   - `feature_farewell_enabled` defaults to `0` (`False`) in Kurumi so Kira's `on_member_remove` embed never double-posts.
   - `feature_chat_xp_enabled` defaults to `1` (`True`) in Kurumi so Kurumi can serve as the primary progression engine, while remaining toggleable to `0` via `/admin config` if Kira is kept for chat XP.
4. **Command Namespace Separation:**
   - All Kurumi operational/admin commands live under `/admin ...` (`/admin config`, `/admin backup`, `/admin sync`, `/admin status`), avoiding collisions with Kira's `/configurar`, `/backup-db`, `/sync`, and `/automod`.

## Consequences

- Zero duplicate welcome/farewell messages out of the box.
- Kira Helper Bot requires zero code changes.
- Migration of welcome/farewell to Kurumi later is a single `/admin config` toggle.
