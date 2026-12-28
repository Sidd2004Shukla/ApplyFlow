-- =============================================================================
-- Migration 001: Scheduled Drip-Send Queue (Neon / Supabase Postgres)
-- =============================================================================

-- 1. Extend outreach.drafts with queued/error statuses, scheduled_for, send_error
ALTER TABLE outreach.drafts
    ADD COLUMN IF NOT EXISTS scheduled_for TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS send_error TEXT;

ALTER TABLE outreach.drafts
    DROP CONSTRAINT IF EXISTS drafts_status_check;

ALTER TABLE outreach.drafts
    ADD CONSTRAINT drafts_status_check CHECK (
        status IN (
            'pending_approval',
            'needs_input',
            'approved',
            'queued',
            'sent',
            'dry_run_sent',
            'rejected',
            'failed',
            'error'
        )
    );

CREATE INDEX IF NOT EXISTS idx_outreach_drafts_queued_due
    ON outreach.drafts (scheduled_for ASC)
    WHERE status = 'queued';

-- 2. Add pacing_delay_minutes & timezone to outreach.users (default 20/day, 15m, Asia/Kolkata)
ALTER TABLE outreach.users
    ADD COLUMN IF NOT EXISTS pacing_delay_minutes INT NOT NULL DEFAULT 15,
    ADD COLUMN IF NOT EXISTS timezone TEXT NOT NULL DEFAULT 'Asia/Kolkata';

ALTER TABLE outreach.users
    ALTER COLUMN daily_send_cap SET DEFAULT 20;
