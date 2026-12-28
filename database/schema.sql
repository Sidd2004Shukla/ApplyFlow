-- =============================================================================
-- AI Job Outreach Agent - Neon PostgreSQL Schema (Phase 1)
-- Uses isolated `outreach` schema so it coexists cleanly in your Neon database.
-- All tables enforce user_id ownership at the backend repository layer.
-- Small PDF resumes (<= 5 MB) are stored in `outreach.resume_files` (BYTEA)
-- for a $0/month zero-extra-service architecture.
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE SCHEMA IF NOT EXISTS outreach;

-- Helper: updated_at trigger
CREATE OR REPLACE FUNCTION outreach.set_updated_at()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$;

-- -----------------------------------------------------------------------------
-- 1. users (profile, encrypted Gmail OAuth tokens, encrypted BYOK keys, safeguards)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS outreach.users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    full_name TEXT,
    -- Gmail OAuth 2.0 (encrypted with Fernet at rest; NEVER returned to client)
    gmail_email TEXT,
    gmail_access_token_enc TEXT,
    gmail_refresh_token_enc TEXT,
    gmail_token_expiry TIMESTAMPTZ,
    gmail_connected BOOLEAN NOT NULL DEFAULT FALSE,
    gmail_needs_reconnect BOOLEAN NOT NULL DEFAULT FALSE,
    -- Optional BYOK AI keys (encrypted with Fernet at rest)
    groq_api_key_enc TEXT,
    groq_key_hint TEXT,
    gemini_api_key_enc TEXT,
    gemini_key_hint TEXT,
    -- Safety & pacing settings
    daily_send_cap INT NOT NULL DEFAULT 25 CHECK (daily_send_cap BETWEEN 1 AND 200),
    pacing_delay_seconds INT NOT NULL DEFAULT 45 CHECK (pacing_delay_seconds BETWEEN 10 AND 600),
    global_pause BOOLEAN NOT NULL DEFAULT FALSE,
    dry_run_mode BOOLEAN NOT NULL DEFAULT TRUE,
    -- Narrow auto-acknowledgement allow-list (OFF by default)
    auto_ack_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    auto_ack_categories TEXT[] NOT NULL DEFAULT '{}',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

DROP TRIGGER IF EXISTS trg_outreach_users_updated_at ON outreach.users;
CREATE TRIGGER trg_outreach_users_updated_at
    BEFORE UPDATE ON outreach.users
    FOR EACH ROW EXECUTE FUNCTION outreach.set_updated_at();

-- -----------------------------------------------------------------------------
-- 2. templates (3 editable templates per user with {{placeholders}})
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS outreach.templates (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES outreach.users(id) ON DELETE CASCADE,
    template_type TEXT NOT NULL CHECK (template_type IN ('initial_outreach', 'follow_up', 'reply_ack')),
    name TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, template_type)
);

CREATE INDEX IF NOT EXISTS idx_outreach_templates_user ON outreach.templates (user_id);

DROP TRIGGER IF EXISTS trg_outreach_templates_updated_at ON outreach.templates;
CREATE TRIGGER trg_outreach_templates_updated_at
    BEFORE UPDATE ON outreach.templates
    FOR EACH ROW EXECUTE FUNCTION outreach.set_updated_at();

-- -----------------------------------------------------------------------------
-- 3. resumes (multi-resume metadata) + resume_files (PDF BYTEA storage <= 5 MB)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS outreach.resumes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES outreach.users(id) ON DELETE CASCADE,
    label TEXT NOT NULL,
    category_tag TEXT NOT NULL, -- e.g. ai, react, backend, general
    short_skill_summary TEXT NOT NULL, -- 3-4 concise bullets for token-saving selection
    original_filename TEXT NOT NULL,
    file_size_bytes INT NOT NULL CHECK (file_size_bytes > 0 AND file_size_bytes <= 5242880),
    mime_type TEXT NOT NULL DEFAULT 'application/pdf' CHECK (mime_type = 'application/pdf'),
    version INT NOT NULL DEFAULT 1,
    is_default BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, category_tag, version)
);

CREATE INDEX IF NOT EXISTS idx_outreach_resumes_user_tag ON outreach.resumes (user_id, category_tag);

DROP TRIGGER IF EXISTS trg_outreach_resumes_updated_at ON outreach.resumes;
CREATE TRIGGER trg_outreach_resumes_updated_at
    BEFORE UPDATE ON outreach.resumes
    FOR EACH ROW EXECUTE FUNCTION outreach.set_updated_at();

CREATE TABLE IF NOT EXISTS outreach.resume_files (
    resume_id UUID PRIMARY KEY REFERENCES outreach.resumes(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES outreach.users(id) ON DELETE CASCADE,
    content BYTEA NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_outreach_resume_files_user ON outreach.resume_files (user_id);

-- -----------------------------------------------------------------------------
-- 4. contacts (imported recruiter contacts with duplicate prevention & opt-out)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS outreach.contacts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES outreach.users(id) ON DELETE CASCADE,
    email TEXT NOT NULL, -- normalized lowercase
    name TEXT, -- never guessed if missing
    company TEXT, -- never guessed if missing
    role TEXT,
    source TEXT,
    custom_hook TEXT,
    notes TEXT,
    selected_resume_tag TEXT,
    selected_resume_id UUID REFERENCES outreach.resumes(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'new' CHECK (
        status IN ('new', 'drafted', 'approved', 'sent', 'replied', 'follow_up_due', 'opted_out', 'bounced', 'closed')
    ),
    opted_out BOOLEAN NOT NULL DEFAULT FALSE,
    opted_out_at TIMESTAMPTZ,
    last_contacted_at TIMESTAMPTZ,
    next_follow_up_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, email)
);

CREATE INDEX IF NOT EXISTS idx_outreach_contacts_user_status ON outreach.contacts (user_id, status);
CREATE INDEX IF NOT EXISTS idx_outreach_contacts_user_followup
    ON outreach.contacts (user_id, next_follow_up_at) WHERE NOT opted_out;

DROP TRIGGER IF EXISTS trg_outreach_contacts_updated_at ON outreach.contacts;
CREATE TRIGGER trg_outreach_contacts_updated_at
    BEFORE UPDATE ON outreach.contacts
    FOR EACH ROW EXECUTE FUNCTION outreach.set_updated_at();

-- -----------------------------------------------------------------------------
-- 5. threads (Gmail thread tracking + classification + summary)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS outreach.threads (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES outreach.users(id) ON DELETE CASCADE,
    contact_id UUID REFERENCES outreach.contacts(id) ON DELETE SET NULL,
    gmail_thread_id TEXT NOT NULL,
    subject TEXT,
    classification TEXT NOT NULL DEFAULT 'unknown' CHECK (
        classification IN (
            'positive_interest', 'referral_offered', 'resume_requested',
            'more_info_requested', 'interview_invitation', 'scheduling',
            'compensation_question', 'rejection', 'out_of_office',
            'unsubscribe_stop', 'spam_irrelevant', 'unknown'
        )
    ),
    summary TEXT,
    suggested_next_step TEXT,
    needs_user_input BOOLEAN NOT NULL DEFAULT FALSE,
    last_message_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, gmail_thread_id)
);

CREATE INDEX IF NOT EXISTS idx_outreach_threads_user_class ON outreach.threads (user_id, classification);

DROP TRIGGER IF EXISTS trg_outreach_threads_updated_at ON outreach.threads;
CREATE TRIGGER trg_outreach_threads_updated_at
    BEFORE UPDATE ON outreach.threads
    FOR EACH ROW EXECUTE FUNCTION outreach.set_updated_at();

-- -----------------------------------------------------------------------------
-- 6. messages (individual inbound/outbound emails; untrusted bodies sanitized in UI)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS outreach.messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES outreach.users(id) ON DELETE CASCADE,
    thread_id UUID NOT NULL REFERENCES outreach.threads(id) ON DELETE CASCADE,
    gmail_message_id TEXT NOT NULL,
    direction TEXT NOT NULL CHECK (direction IN ('inbound', 'outbound')),
    sender_email TEXT NOT NULL,
    recipient_email TEXT NOT NULL,
    subject TEXT,
    body_text TEXT,
    body_html_raw TEXT, -- ALWAYS sanitize before rendering in frontend
    has_attachments BOOLEAN NOT NULL DEFAULT FALSE,
    sent_at TIMESTAMPTZ,
    processed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, gmail_message_id)
);

CREATE INDEX IF NOT EXISTS idx_outreach_messages_thread ON outreach.messages (thread_id, sent_at ASC);

-- -----------------------------------------------------------------------------
-- 7. drafts (one-to-one approval-first outbound drafts with idempotency keys)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS outreach.drafts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES outreach.users(id) ON DELETE CASCADE,
    contact_id UUID NOT NULL REFERENCES outreach.contacts(id) ON DELETE CASCADE,
    thread_id UUID REFERENCES outreach.threads(id) ON DELETE SET NULL,
    resume_id UUID REFERENCES outreach.resumes(id) ON DELETE SET NULL,
    resume_version INT,
    draft_type TEXT NOT NULL CHECK (draft_type IN ('initial_outreach', 'follow_up', 'reply')),
    recipient_email TEXT NOT NULL,
    subject TEXT NOT NULL,
    body_text TEXT NOT NULL,
    idempotency_key TEXT NOT NULL UNIQUE, -- prevents duplicate sends
    status TEXT NOT NULL DEFAULT 'pending_approval' CHECK (
        status IN ('pending_approval', 'needs_input', 'approved', 'sent', 'dry_run_sent', 'rejected', 'failed')
    ),
    model_used TEXT,
    gmail_message_id TEXT,
    gmail_thread_id TEXT,
    error_message TEXT,
    approved_at TIMESTAMPTZ,
    sent_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_outreach_drafts_user_status ON outreach.drafts (user_id, status);

DROP TRIGGER IF EXISTS trg_outreach_drafts_updated_at ON outreach.drafts;
CREATE TRIGGER trg_outreach_drafts_updated_at
    BEFORE UPDATE ON outreach.drafts
    FOR EACH ROW EXECUTE FUNCTION outreach.set_updated_at();

-- -----------------------------------------------------------------------------
-- 8. user_questions (human-in-the-loop queue for missing personal facts)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS outreach.user_questions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES outreach.users(id) ON DELETE CASCADE,
    thread_id UUID REFERENCES outreach.threads(id) ON DELETE CASCADE,
    draft_id UUID REFERENCES outreach.drafts(id) ON DELETE SET NULL,
    category TEXT NOT NULL CHECK (
        category IN (
            'joining_date', 'notice_period', 'compensation', 'relocation',
            'interview_slots', 'work_authorization', 'competing_offers',
            'offer_decision', 'other'
        )
    ),
    question TEXT NOT NULL,
    answer TEXT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'answered', 'dismissed')),
    answered_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_outreach_questions_user_status ON outreach.user_questions (user_id, status);

-- -----------------------------------------------------------------------------
-- 9. approvals (explicit human sign-off records for outbound sends)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS outreach.approvals (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES outreach.users(id) ON DELETE CASCADE,
    draft_id UUID NOT NULL REFERENCES outreach.drafts(id) ON DELETE CASCADE,
    decision TEXT NOT NULL CHECK (decision IN ('approved', 'edited_and_approved', 'rejected')),
    reviewer_note TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_outreach_approvals_user_draft ON outreach.approvals (user_id, draft_id);

-- -----------------------------------------------------------------------------
-- 10. audit_events (immutable log of sends, syncs, approvals, errors)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS outreach.audit_events (
    id BIGSERIAL PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES outreach.users(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    entity_type TEXT,
    entity_id TEXT,
    model_used TEXT,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_outreach_audit_events_user_created
    ON outreach.audit_events (user_id, created_at DESC);

-- -----------------------------------------------------------------------------
-- 11. sync_state (incremental Gmail history cursors per user)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS outreach.sync_state (
    user_id UUID PRIMARY KEY REFERENCES outreach.users(id) ON DELETE CASCADE,
    gmail_history_id TEXT,
    last_synced_at TIMESTAMPTZ,
    last_status TEXT NOT NULL DEFAULT 'never' CHECK (last_status IN ('never', 'ok', 'token_expired', 'error')),
    last_error TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

DROP TRIGGER IF EXISTS trg_outreach_sync_state_updated_at ON outreach.sync_state;
CREATE TRIGGER trg_outreach_sync_state_updated_at
    BEFORE UPDATE ON outreach.sync_state
    FOR EACH ROW EXECUTE FUNCTION outreach.set_updated_at();
