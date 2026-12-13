-- 0002_phase1_core_gameplay.sql
-- Phase 1 MVP: users, progression, simple coins economy (wallet/bank/ledger),
-- inventory, dynamic shop listings, and achievements.

CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    bio TEXT NOT NULL DEFAULT '',
    accent_color TEXT NOT NULL DEFAULT '',
    banner_url TEXT NOT NULL DEFAULT '',
    active_title TEXT NOT NULL DEFAULT '',
    dm_notifications INTEGER NOT NULL DEFAULT 1 CHECK (dm_notifications IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS user_progression (
    user_id INTEGER PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    level INTEGER NOT NULL DEFAULT 0 CHECK (level >= 0),
    xp INTEGER NOT NULL DEFAULT 0 CHECK (xp >= 0),
    total_xp INTEGER NOT NULL DEFAULT 0 CHECK (total_xp >= 0),
    messages_count INTEGER NOT NULL DEFAULT 0 CHECK (messages_count >= 0),
    daily_streak INTEGER NOT NULL DEFAULT 0 CHECK (daily_streak >= 0),
    best_daily_streak INTEGER NOT NULL DEFAULT 0 CHECK (best_daily_streak >= 0),
    last_daily_at TEXT,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_user_progression_rank
    ON user_progression (level DESC, xp DESC, updated_at ASC);

CREATE TABLE IF NOT EXISTS wallets (
    user_id INTEGER PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    wallet_balance INTEGER NOT NULL DEFAULT 0 CHECK (wallet_balance >= 0),
    bank_balance INTEGER NOT NULL DEFAULT 0 CHECK (bank_balance >= 0),
    bank_capacity INTEGER NOT NULL DEFAULT 5000 CHECK (bank_capacity >= 0),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    CHECK (bank_balance <= bank_capacity)
);

CREATE INDEX IF NOT EXISTS idx_wallets_wealth
    ON wallets ((wallet_balance + bank_balance) DESC);

CREATE TABLE IF NOT EXISTS economy_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    currency TEXT NOT NULL CHECK (currency IN ('wallet', 'bank')),
    delta INTEGER NOT NULL,
    balance_after INTEGER NOT NULL CHECK (balance_after >= 0),
    source TEXT NOT NULL,
    reference_id TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_economy_ledger_user_time
    ON economy_ledger (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS user_inventory (
    user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    item_id TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity > 0),
    metadata_json TEXT NOT NULL DEFAULT '{}',
    PRIMARY KEY (user_id, item_id)
);

CREATE TABLE IF NOT EXISTS shop_listings (
    listing_id TEXT PRIMARY KEY,
    item_id TEXT,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    reward_type TEXT NOT NULL CHECK (reward_type IN ('item', 'role', 'title')),
    reward_ref TEXT NOT NULL,
    price INTEGER NOT NULL CHECK (price >= 0),
    stock INTEGER CHECK (stock IS NULL OR stock >= 0),
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    sort_order INTEGER NOT NULL DEFAULT 100
);

CREATE TABLE IF NOT EXISTS user_achievements (
    user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    achievement_id TEXT NOT NULL,
    unlocked_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    is_pinned INTEGER NOT NULL DEFAULT 0 CHECK (is_pinned IN (0, 1)),
    PRIMARY KEY (user_id, achievement_id)
);
