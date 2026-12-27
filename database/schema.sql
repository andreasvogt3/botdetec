-- Final Neon PostgreSQL schema for botdetec (Phase 2)
-- Replaces legacy test tables (bot_records, bot_events) with accounts, posts, and campaigns.

DROP TABLE IF EXISTS bot_events CASCADE;
DROP TABLE IF EXISTS bot_records CASCADE;

CREATE TABLE IF NOT EXISTS accounts (
    account_id TEXT PRIMARY KEY,
    platform TEXT NOT NULL CHECK (platform IN ('youtube', 'x', 'reddit')),
    platform_account_id TEXT NOT NULL,
    handle TEXT,
    display_name TEXT,
    account_created_at TIMESTAMPTZ,
    account_age_days DOUBLE PRECISION,
    followers_count INTEGER,
    following_count INTEGER,
    media_count INTEGER,
    hidden_subscribers BOOLEAN NOT NULL DEFAULT FALSE,
    is_default_avatar BOOLEAN NOT NULL DEFAULT FALSE,
    bot_score DOUBLE PRECISION NOT NULL DEFAULT 0.0 CHECK (bot_score >= 0.0 AND bot_score <= 100.0),
    bot_type TEXT NOT NULL DEFAULT 'Unauffällig',
    indicators JSONB NOT NULL DEFAULT '{}'::jsonb,
    profile_metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (platform, platform_account_id)
);

CREATE TABLE IF NOT EXISTS posts (
    post_id TEXT PRIMARY KEY,
    platform TEXT NOT NULL CHECK (platform IN ('youtube', 'x', 'reddit')),
    platform_post_id TEXT NOT NULL,
    account_id TEXT NOT NULL REFERENCES accounts(account_id) ON DELETE CASCADE,
    target_context TEXT NOT NULL,
    parent_post_id TEXT,
    is_reply BOOLEAN NOT NULL DEFAULT FALSE,
    text TEXT NOT NULL,
    lang TEXT,
    hashtags JSONB NOT NULL DEFAULT '[]'::jsonb,
    urls JSONB NOT NULL DEFAULT '[]'::jsonb,
    published_at TIMESTAMPTZ,
    like_count INTEGER NOT NULL DEFAULT 0,
    cluster_id TEXT,
    nlp_metrics JSONB NOT NULL DEFAULT '{}'::jsonb,
    behavior_metrics JSONB NOT NULL DEFAULT '{}'::jsonb,
    raw_metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (platform, platform_post_id)
);

ALTER TABLE posts
    ADD COLUMN IF NOT EXISTS raw_metadata JSONB NOT NULL DEFAULT '{}'::jsonb;

CREATE TABLE IF NOT EXISTS campaigns (
    campaign_id TEXT PRIMARY KEY,
    platform TEXT NOT NULL CHECK (platform IN ('youtube', 'x', 'reddit')),
    target_context TEXT NOT NULL,
    cluster_id TEXT,
    campaign_type TEXT NOT NULL,
    patient_zero_account_id TEXT REFERENCES accounts(account_id) ON DELETE SET NULL,
    account_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    account_count INTEGER NOT NULL DEFAULT 0,
    post_count INTEGER NOT NULL DEFAULT 0,
    avg_bot_score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    first_post_at TIMESTAMPTZ,
    last_post_at TIMESTAMPTZ,
    coordination_signals JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Indexes on bot_score, platform, target_context, cluster_id, and foreign keys
CREATE INDEX IF NOT EXISTS idx_accounts_bot_score
    ON accounts (bot_score DESC);

CREATE INDEX IF NOT EXISTS idx_accounts_bot_score_id
    ON accounts (bot_score DESC, account_id ASC);

CREATE INDEX IF NOT EXISTS idx_accounts_platform
    ON accounts (platform);

CREATE INDEX IF NOT EXISTS idx_accounts_platform_bot_score
    ON accounts (platform, bot_score DESC);

CREATE INDEX IF NOT EXISTS idx_posts_platform
    ON posts (platform);

CREATE INDEX IF NOT EXISTS idx_posts_target_context
    ON posts (target_context);

CREATE INDEX IF NOT EXISTS idx_posts_published_at
    ON posts (published_at DESC NULLS LAST, post_id ASC);

CREATE INDEX IF NOT EXISTS idx_posts_updated_created
    ON posts (COALESCE(updated_at, created_at));

CREATE INDEX IF NOT EXISTS idx_posts_created_updated
    ON posts (COALESCE(created_at, updated_at));

CREATE INDEX IF NOT EXISTS idx_posts_cluster_id
    ON posts (cluster_id)
    WHERE cluster_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_posts_account_id
    ON posts (account_id);

CREATE INDEX IF NOT EXISTS idx_campaigns_platform
    ON campaigns (platform);

CREATE INDEX IF NOT EXISTS idx_campaigns_target_context
    ON campaigns (target_context);

CREATE INDEX IF NOT EXISTS idx_campaigns_cluster_id
    ON campaigns (cluster_id);

CREATE INDEX IF NOT EXISTS idx_campaigns_score_count
    ON campaigns (avg_bot_score DESC, account_count DESC);

CREATE TABLE IF NOT EXISTS watchlist (
    id SERIAL PRIMARY KEY,
    platform TEXT NOT NULL CHECK (platform IN ('youtube', 'x', 'reddit')),
    target_value TEXT NOT NULL UNIQUE,
    display_label TEXT,
    config JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    last_scanned_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_campaigns_patient_zero
    ON campaigns (patient_zero_account_id);

CREATE INDEX IF NOT EXISTS idx_watchlist_platform_active
    ON watchlist (platform, is_active);

CREATE TABLE IF NOT EXISTS account_labels (
    account_id TEXT PRIMARY KEY REFERENCES accounts(account_id) ON DELETE CASCADE,
    platform TEXT NOT NULL CHECK (platform IN ('youtube', 'x', 'reddit')),
    label TEXT NOT NULL CHECK (label IN ('bot', 'human')),
    notes TEXT,
    labeled_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_account_labels_label
    ON account_labels (label);

-- Idempotent constraint migration for existing databases (adds 'reddit')
DO $$
DECLARE
    tbl TEXT;
    con TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY['accounts', 'posts', 'campaigns', 'watchlist', 'account_labels']
    LOOP
        FOR con IN
            SELECT c.conname
            FROM pg_constraint c
            JOIN pg_class t ON t.oid = c.conrelid
            WHERE t.relname = tbl
              AND c.contype = 'c'
              AND pg_get_constraintdef(c.oid) LIKE '%platform%'
        LOOP
            EXECUTE format('ALTER TABLE %I DROP CONSTRAINT %I', tbl, con);
        END LOOP;
        EXECUTE format(
            'ALTER TABLE %I ADD CONSTRAINT %I CHECK (platform IN (''youtube'', ''x'', ''reddit''))',
            tbl,
            tbl || '_platform_check'
        );
    END LOOP;
END $$;

CREATE TABLE IF NOT EXISTS content_insights (
    scope_type TEXT NOT NULL CHECK (scope_type IN ('global', 'topic', 'campaign')),
    scope_key TEXT NOT NULL,
    headline TEXT NOT NULL,
    summary TEXT NOT NULL,
    key_theses JSONB NOT NULL DEFAULT '[]'::jsonb,
    framing_profile JSONB NOT NULL DEFAULT '[]'::jsonb,
    rhetoric_signals JSONB NOT NULL DEFAULT '[]'::jsonb,
    narrative_titles JSONB NOT NULL DEFAULT '{}'::jsonb,
    sample_posts INTEGER NOT NULL DEFAULT 0,
    suspicious_posts INTEGER NOT NULL DEFAULT 0,
    baseline_posts INTEGER NOT NULL DEFAULT 0,
    confidence TEXT NOT NULL DEFAULT 'Gering',
    mode TEXT NOT NULL DEFAULT 'deterministic',
    model_name TEXT,
    generated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (scope_type, scope_key)
);

CREATE INDEX IF NOT EXISTS idx_content_insights_scope_type
    ON content_insights (scope_type, generated_at DESC);


