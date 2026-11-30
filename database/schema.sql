-- Bot detection PostgreSQL schema for Neon
-- Safe to run repeatedly (idempotent).

CREATE TABLE IF NOT EXISTS bot_records (
    id BIGSERIAL PRIMARY KEY,
    external_id TEXT NOT NULL UNIQUE,
    platform TEXT NOT NULL DEFAULT 'unknown',
    username TEXT,
    bot_score DOUBLE PRECISION NOT NULL CHECK (bot_score >= 0.0 AND bot_score <= 1.0),
    is_bot BOOLEAN NOT NULL DEFAULT FALSE,
    confidence DOUBLE PRECISION CHECK (confidence IS NULL OR (confidence >= 0.0 AND confidence <= 1.0)),
    detection_reason TEXT,
    features JSONB NOT NULL DEFAULT '{}'::jsonb,
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS bot_events (
    id BIGSERIAL PRIMARY KEY,
    bot_record_id BIGINT NOT NULL REFERENCES bot_records(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    source_ip INET,
    user_agent TEXT,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    score_delta DOUBLE PRECISION,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_bot_records_platform_is_bot
    ON bot_records (platform, is_bot);

CREATE INDEX IF NOT EXISTS idx_bot_records_bot_score
    ON bot_records (bot_score DESC);

CREATE INDEX IF NOT EXISTS idx_bot_events_bot_record_id
    ON bot_events (bot_record_id);

CREATE INDEX IF NOT EXISTS idx_bot_events_occurred_at
    ON bot_events (occurred_at DESC);
