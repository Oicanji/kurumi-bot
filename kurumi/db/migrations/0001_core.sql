-- 0001_core.sql
-- Phase 0 foundational tables: guild settings (with Kira coexistence flags)
-- and durable, idempotent event bus outbox.

CREATE TABLE IF NOT EXISTS guild_settings (
    guild_id INTEGER PRIMARY KEY,
    log_channel_id INTEGER,
    levelup_channel_id INTEGER,
    welcome_channel_id INTEGER,
    farewell_channel_id INTEGER,
    birthday_channel_id INTEGER,
    starboard_channel_id INTEGER,
    suggestions_channel_id INTEGER,
    staff_role_ids TEXT NOT NULL DEFAULT '[]',
    feature_chat_xp_enabled INTEGER NOT NULL DEFAULT 1 CHECK (feature_chat_xp_enabled IN (0, 1)),
    feature_welcome_enabled INTEGER NOT NULL DEFAULT 0 CHECK (feature_welcome_enabled IN (0, 1)),
    feature_farewell_enabled INTEGER NOT NULL DEFAULT 0 CHECK (feature_farewell_enabled IN (0, 1)),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS domain_events_outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    event_type TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'processing', 'completed', 'dead_letter')),
    attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    max_attempts INTEGER NOT NULL DEFAULT 5 CHECK (max_attempts >= 1),
    next_retry_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    last_error TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    processed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_outbox_status_retry
    ON domain_events_outbox (status, next_retry_at);

CREATE TABLE IF NOT EXISTS processed_events (
    handler_name TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    event_id TEXT NOT NULL,
    processed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    PRIMARY KEY (handler_name, idempotency_key)
);

CREATE INDEX IF NOT EXISTS idx_processed_events_event_id
    ON processed_events (event_id);
