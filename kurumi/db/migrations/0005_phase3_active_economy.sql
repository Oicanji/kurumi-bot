-- 0005_phase3_active_economy.sql (SQLite)
-- Phase 3: Professions, daily/weekly quests, and server lottery.

CREATE TABLE IF NOT EXISTS user_professions (
    user_id INTEGER PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    job_id TEXT NOT NULL,
    job_level INTEGER NOT NULL DEFAULT 1 CHECK (job_level >= 1),
    job_xp INTEGER NOT NULL DEFAULT 0 CHECK (job_xp >= 0),
    shifts_total INTEGER NOT NULL DEFAULT 0 CHECK (shifts_total >= 0),
    shift_chain INTEGER NOT NULL DEFAULT 0 CHECK (shift_chain >= 0),
    last_shift_at TEXT
);

CREATE TABLE IF NOT EXISTS user_quests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    quest_id TEXT NOT NULL,
    period_type TEXT NOT NULL CHECK (period_type IN ('daily', 'weekly')),
    period_key TEXT NOT NULL,
    progress INTEGER NOT NULL DEFAULT 0 CHECK (progress >= 0),
    target INTEGER NOT NULL CHECK (target >= 1),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'completed', 'claimed')),
    expires_at TEXT NOT NULL,
    UNIQUE (user_id, quest_id, period_key)
);

CREATE INDEX IF NOT EXISTS idx_user_quests_user_period
    ON user_quests (user_id, period_key, status);

CREATE TABLE IF NOT EXISTS lottery_rounds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    pot INTEGER NOT NULL DEFAULT 0 CHECK (pot >= 0),
    ticket_price INTEGER NOT NULL DEFAULT 200 CHECK (ticket_price >= 1),
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'drawn')),
    winner_id INTEGER,
    ends_at TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_lottery_rounds_status_ends
    ON lottery_rounds (status, ends_at);

CREATE TABLE IF NOT EXISTS lottery_tickets (
    round_id INTEGER NOT NULL REFERENCES lottery_rounds(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    ticket_count INTEGER NOT NULL CHECK (ticket_count > 0),
    PRIMARY KEY (round_id, user_id)
);
