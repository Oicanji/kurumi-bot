# ADR-0004: Shared Managed PostgreSQL for Profile & XP (Kira + Kurumi)

- **Status:** Accepted
- **Date:** 2026-12-13

## Context

Kira Helper Bot and Kurumi run on separate cloud PaaS hosts. Both bots must share member profiles (`bio`, `accent_color`, `banner_url`, staff `badges`) and XP/level/ranking while operating independently even if the other bot restarts or redeploys.

## Decision

1. **Shared Managed PostgreSQL:** Production uses a managed PostgreSQL instance (e.g. Neon or Supabase).
   - **Kurumi** stores all production tables in PostgreSQL when `DATABASE_URL` is configured (falling back to local SQLite `DB_PATH` for local development and fast unit tests).
   - **Kira Helper Bot** keeps moderation (`warns`) and server configuration (`guild_config`) in local SQLite, and connects via `SHARED_DATABASE_URL` (`asyncpg`) solely for `users`, `user_progression`, `user_badges`, and durable `domain_events_outbox` writes.
2. **Single Chat-XP Writer:** Kurumi owns `on_message` chat XP. When `SHARED_DATABASE_URL` is set, Kira disables its `on_message` XP listener to prevent duplicate XP, while keeping `/xp`, `/ranking`, `/dar-xp`, `/remover-xp`, and `/resetar-xp` synced to PostgreSQL.
3. **Cross-Bot Durable Level-Up Events:** When Kira's `/dar-xp` levels up a member, Kira inserts a durable `progression.level_up` event into `domain_events_outbox` (`idempotency_key = "level_up:{user_id}:{level}"`, `ON CONFLICT DO NOTHING`) inside the same PostgreSQL transaction. Kurumi's outbox dispatcher processes it idempotently to award achievements/rewards.
4. **Unified `/perfil` & `/editar-perfil`:** Both bots keep `/perfil` and `/editar-perfil` backed by the same PostgreSQL tables.
