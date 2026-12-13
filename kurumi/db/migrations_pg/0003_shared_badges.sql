-- 0003_shared_badges.sql (PostgreSQL)

CREATE TABLE IF NOT EXISTS user_badges (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    granted_by BIGINT NOT NULL,
    created_at TEXT NOT NULL DEFAULT to_char(NOW() AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"'),
    UNIQUE (user_id, name)
);

CREATE INDEX IF NOT EXISTS idx_user_badges_user_id
    ON user_badges (user_id);
