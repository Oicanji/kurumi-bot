-- 0004_phase2_social_community.sql (PostgreSQL)

CREATE TABLE IF NOT EXISTS social_stats (
    user_id BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    action_type TEXT NOT NULL,
    given_count INTEGER NOT NULL DEFAULT 0 CHECK (given_count >= 0),
    received_count INTEGER NOT NULL DEFAULT 0 CHECK (received_count >= 0),
    PRIMARY KEY (user_id, action_type)
);

CREATE TABLE IF NOT EXISTS social_pair_stats (
    user_a BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    user_b BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    action_type TEXT NOT NULL,
    count INTEGER NOT NULL DEFAULT 0 CHECK (count >= 0),
    affinity_points INTEGER NOT NULL DEFAULT 0 CHECK (affinity_points >= 0),
    PRIMARY KEY (user_a, user_b, action_type),
    CHECK (user_a < user_b)
);

CREATE TABLE IF NOT EXISTS user_charisma (
    user_id BIGINT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    points INTEGER NOT NULL DEFAULT 0 CHECK (points >= 0),
    last_given_at TEXT
);

CREATE TABLE IF NOT EXISTS marriages (
    id BIGSERIAL PRIMARY KEY,
    user_a BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    user_b BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    proposer_id BIGINT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'married', 'declined', 'divorced')),
    created_at TEXT NOT NULL DEFAULT to_char(NOW() AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
    married_at TEXT,
    UNIQUE (user_a, user_b),
    CHECK (user_a < user_b)
);

CREATE TABLE IF NOT EXISTS love_trees (
    marriage_id BIGINT PRIMARY KEY REFERENCES marriages(id) ON DELETE CASCADE,
    name TEXT NOT NULL DEFAULT 'árvore do amor',
    level INTEGER NOT NULL DEFAULT 1 CHECK (level >= 1),
    xp INTEGER NOT NULL DEFAULT 0 CHECK (xp >= 0),
    last_watered_a TEXT,
    last_watered_b TEXT,
    updated_at TEXT NOT NULL DEFAULT to_char(NOW() AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"')
);

CREATE TABLE IF NOT EXISTS user_blocks (
    blocker_id BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    blocked_id BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    created_at TEXT NOT NULL DEFAULT to_char(NOW() AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
    PRIMARY KEY (blocker_id, blocked_id),
    CHECK (blocker_id != blocked_id)
);

CREATE TABLE IF NOT EXISTS user_birthdays (
    user_id BIGINT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    month INTEGER NOT NULL CHECK (month BETWEEN 1 AND 12),
    day INTEGER NOT NULL CHECK (day BETWEEN 1 AND 31),
    last_celebrated_year INTEGER
);

CREATE INDEX IF NOT EXISTS idx_birthdays_month_day
    ON user_birthdays (month, day);

CREATE TABLE IF NOT EXISTS giveaways (
    id BIGSERIAL PRIMARY KEY,
    guild_id BIGINT NOT NULL,
    channel_id BIGINT NOT NULL,
    message_id BIGINT,
    host_id BIGINT NOT NULL,
    prize TEXT NOT NULL,
    winners_count INTEGER NOT NULL DEFAULT 1 CHECK (winners_count >= 1),
    coin_reward BIGINT NOT NULL DEFAULT 0 CHECK (coin_reward >= 0),
    ends_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'ended', 'cancelled'))
);

CREATE INDEX IF NOT EXISTS idx_giveaways_status_ends
    ON giveaways (status, ends_at);

CREATE TABLE IF NOT EXISTS giveaway_entries (
    giveaway_id BIGINT NOT NULL REFERENCES giveaways(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL,
    PRIMARY KEY (giveaway_id, user_id)
);

CREATE TABLE IF NOT EXISTS suggestions (
    id BIGSERIAL PRIMARY KEY,
    guild_id BIGINT NOT NULL,
    channel_id BIGINT NOT NULL,
    message_id BIGINT,
    author_id BIGINT NOT NULL,
    content TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'approved', 'rejected')),
    staff_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT to_char(NOW() AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"')
);

CREATE TABLE IF NOT EXISTS suggestion_votes (
    suggestion_id BIGINT NOT NULL REFERENCES suggestions(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL,
    vote INTEGER NOT NULL CHECK (vote IN (-1, 1)),
    PRIMARY KEY (suggestion_id, user_id)
);

CREATE TABLE IF NOT EXISTS starboard_entries (
    source_message_id BIGINT PRIMARY KEY,
    guild_id BIGINT NOT NULL,
    source_channel_id BIGINT NOT NULL,
    author_id BIGINT NOT NULL,
    starboard_message_id BIGINT NOT NULL,
    star_count INTEGER NOT NULL DEFAULT 0 CHECK (star_count >= 0)
);

CREATE TABLE IF NOT EXISTS polls (
    id BIGSERIAL PRIMARY KEY,
    guild_id BIGINT NOT NULL,
    channel_id BIGINT NOT NULL,
    message_id BIGINT,
    author_id BIGINT NOT NULL,
    question TEXT NOT NULL,
    options_json TEXT NOT NULL,
    multi_select INTEGER NOT NULL DEFAULT 0 CHECK (multi_select IN (0, 1)),
    ends_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'ended'))
);

CREATE INDEX IF NOT EXISTS idx_polls_status_ends
    ON polls (status, ends_at);

CREATE TABLE IF NOT EXISTS poll_votes (
    poll_id BIGINT NOT NULL REFERENCES polls(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL,
    option_idx INTEGER NOT NULL CHECK (option_idx >= 0),
    PRIMARY KEY (poll_id, user_id, option_idx)
);
