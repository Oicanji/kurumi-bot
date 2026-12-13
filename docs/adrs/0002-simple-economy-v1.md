# ADR-0002: Simple V1 Economy Scope

- **Status:** Accepted
- **Date:** 2026-12-13

## Context

Nekotina's mature economy includes multiple currencies (Coins, Sakuras, Server Coins, Nekobits), crafting, golems, player markets, and auctions. Implementing all of these in V1 would add unnecessary complexity before the core community loop is validated.

## Decision

1. **Phase 1 (MVP Economy)** introduces **one primary currency (`coins`)** split into Wallet and Bank, backed by an append-only `economy_ledger` table for full auditability.
2. Core V1 economy features are limited to:
   - `/balance`, `/deposit`, `/withdraw`, `/pay`
   - `/daily` (with streak tracking)
   - `/shop`, `/inventory`, `/use` (static item catalog + admin-configurable server rewards)
3. Secondary loyalty currencies, professions/jobs, gathering zones, crafting, player-to-player escrow trades, and lotteries are strictly deferred to **Phase 3** as outlined in the roadmap.

## Consequences

- Faster, cleaner Phase 1 delivery with strong double-spend and ledger integrity tests.
- Database contracts remain extensible for Phase 3 without premature tables or columns.
