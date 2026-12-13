# ADR-0003: Lowercase UI & Message Style Convention

- **Status:** Accepted
- **Date:** 2026-12-13

## Context

Kira Helper Bot uses a consistent lowercase aesthetic across all Discord embeds, command descriptions, button labels, modal titles, error messages, and footers. Maintaining the same visual voice in Kurumi keeps the server experience cohesive.

## Decision

All user-facing Discord text in Kurumi MUST be **lowercase**:
- Embed titles, descriptions, field names, and footers (including server/user labels where appropriate).
- Slash command descriptions and parameter descriptions.
- Button labels, select placeholders, and modal titles/labels.
- Domain error messages (`KurumiError.user_message`) and global error handler responses.

Internal developer logs (`logging`), Python identifiers, and code comments remain standard casing.
