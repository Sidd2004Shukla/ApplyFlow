-- =============================================================================
-- AI Job Outreach Agent - Supabase Postgres Schema (Phase 1)
-- Security model: strict per-user isolation via user_id + Row Level Security
-- =============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Helper: updated_at trigger
CREATE OR REPLACE FUNCTION public.set_updated_at()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$;

-- -----------------------------------------------------------------------------
-- 1. users (profile, encrypted Gmail OAuth tokens, encrypted BYOK keys, safeguards)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.users (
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

CREATE TRIGGER trg_users_updated_at
    BEFORE UPDATE ON public.users
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

-- -----------------------------------------------------------------------------
-- 2. templates (3 editable templates per user with {{placeholders}})
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.templates (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    template_type TEXT NOT NULL CHECK (template_type IN ('initial_outreach', 'follow_up', 'reply_ack')),
    name TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, template_type)
);

CREATE INDEX IF NOT EXISTS idx_templates_user ON public.templates (user_id);

CREATE TRIGGER trg_templates_updated_at
    BEFORE UPDATE ON public.templates
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

-- -----------------------------------------------------------------------------
-- 3. resumes (multi-resume metadata; PDFs live in private Supabase Storage)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.resumes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    label TEXT NOT NULL,
    category_tag TEXT NOT NULL, -- e.g. ai, react, backend, general
    short_skill_summary TEXT NOT NULL, -- 3-4 concise bullets for token-saving selection
    storage_path TEXT NOT NULL, -- e.g. {user_id}/{resume_id}.pdf
    original_filename TEXT NOT NULL,
    file_size_bytes INT NOT NULL CHECK (file_size_bytes > 0 AND file_size_bytes <= 5242880),
    mime_type TEXT NOT NULL DEFAULT 'application/pdf' CHECK (mime_type = 'application/pdf'),
    version INT NOT NULL DEFAULT 1,
    is_default BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, category_tag, version)
);

CREATE INDEX IF NOT EXISTS idx_resumes_user_tag ON public.resumes (user_id, category_tag);

CREATE TRIGGER trg_resumes_updated_at
    BEFORE UPDATE ON public.resumes
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

-- -----------------------------------------------------------------------------
-- 4. contacts (imported recruiter contacts with duplicate prevention & opt-out)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.contacts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    email TEXT NOT NULL, -- normalized lowercase
    name TEXT, -- never guessed if missing
    company TEXT, -- never guessed if missing
    role TEXT,
    source TEXT,
    custom_hook TEXT,
    notes TEXT,
    selected_resume_tag TEXT,
    selected_resume_id UUID REFERENCES public.resumes(id) ON DELETE SET NULL,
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

CREATE INDEX IF NOT EXISTS idx_contacts_user_status ON public.contacts (user_id, status);
CREATE INDEX IF NOT EXISTS idx_contacts_user_followup ON public.contacts (user_id, next_follow_up_at) WHERE NOT opted_out;

CREATE TRIGGER trg_contacts_updated_at
    BEFORE UPDATE ON public.contacts
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

-- -----------------------------------------------------------------------------
-- 5. threads (Gmail thread tracking + classification + summary)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.threads (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    contact_id UUID REFERENCES public.contacts(id) ON DELETE SET NULL,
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

CREATE INDEX IF NOT EXISTS idx_threads_user_class ON public.threads (user_id, classification);

CREATE TRIGGER trg_threads_updated_at
    BEFORE UPDATE ON public.threads
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

-- -----------------------------------------------------------------------------
-- 6. messages (individual inbound/outbound emails; untrusted bodies sanitized in UI)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    thread_id UUID NOT NULL REFERENCES public.threads(id) ON DELETE CASCADE,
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

CREATE INDEX IF NOT EXISTS idx_messages_thread ON public.messages (thread_id, sent_at ASC);

-- -----------------------------------------------------------------------------
-- 7. drafts (one-to-one approval-first outbound drafts with idempotency keys)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.drafts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    contact_id UUID NOT NULL REFERENCES public.contacts(id) ON DELETE CASCADE,
    thread_id UUID REFERENCES public.threads(id) ON DELETE SET NULL,
    resume_id UUID REFERENCES public.resumes(id) ON DELETE SET NULL,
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

CREATE INDEX IF NOT EXISTS idx_drafts_user_status ON public.drafts (user_id, status);

CREATE TRIGGER trg_drafts_updated_at
    BEFORE UPDATE ON public.drafts
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

-- -----------------------------------------------------------------------------
-- 8. user_questions (human-in-the-loop queue for missing personal facts)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.user_questions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    thread_id UUID REFERENCES public.threads(id) ON DELETE CASCADE,
    draft_id UUID REFERENCES public.drafts(id) ON DELETE SET NULL,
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

CREATE INDEX IF NOT EXISTS idx_user_questions_user_status ON public.user_questions (user_id, status);

-- -----------------------------------------------------------------------------
-- 9. approvals (explicit human sign-off records for outbound sends)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.approvals (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    draft_id UUID NOT NULL REFERENCES public.drafts(id) ON DELETE CASCADE,
    decision TEXT NOT NULL CHECK (decision IN ('approved', 'edited_and_approved', 'rejected')),
    reviewer_note TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_approvals_user_draft ON public.approvals (user_id, draft_id);

-- -----------------------------------------------------------------------------
-- 10. audit_events (immutable log of sends, syncs, approvals, errors)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.audit_events (
    id BIGSERIAL PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL, -- e.g. draft_created, draft_approved, email_sent, sync_completed, token_expired
    entity_type TEXT,
    entity_id TEXT,
    model_used TEXT,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_audit_events_user_created ON public.audit_events (user_id, created_at DESC);

-- -----------------------------------------------------------------------------
-- 11. sync_state (incremental Gmail history cursors per user)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.sync_state (
    user_id UUID PRIMARY KEY REFERENCES public.users(id) ON DELETE CASCADE,
    gmail_history_id TEXT,
    last_synced_at TIMESTAMPTZ,
    last_status TEXT NOT NULL DEFAULT 'never' CHECK (last_status IN ('never', 'ok', 'token_expired', 'error')),
    last_error TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TRIGGER trg_sync_state_updated_at
    BEFORE UPDATE ON public.sync_state
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

-- -----------------------------------------------------------------------------
-- Row Level Security (Strict Multi-User Isolation)
-- Note: FastAPI uses service_role on the backend with explicit user_id checks,
-- and RLS protects direct Supabase client access against cross-user reads/writes.
-- -----------------------------------------------------------------------------
ALTER TABLE public.users ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.templates ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.resumes ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.contacts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.threads ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.drafts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.user_questions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.approvals ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.audit_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.sync_state ENABLE ROW LEVEL SECURITY;

CREATE POLICY users_self_policy ON public.users
    USING (auth.uid() = id) WITH CHECK (auth.uid() = id);
CREATE POLICY templates_owner_policy ON public.templates
    USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);
CREATE POLICY resumes_owner_policy ON public.resumes
    USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);
CREATE POLICY contacts_owner_policy ON public.contacts
    USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);
CREATE POLICY threads_owner_policy ON public.threads
    USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);
CREATE POLICY messages_owner_policy ON public.messages
    USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);
CREATE POLICY drafts_owner_policy ON public.drafts
    USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);
CREATE POLICY questions_owner_policy ON public.user_questions
    USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);
CREATE POLICY approvals_owner_policy ON public.approvals
    USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);
CREATE POLICY audit_owner_policy ON public.audit_events
    USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);
CREATE POLICY sync_owner_policy ON public.sync_state
    USING (auth.uid() = user_id) WITH CHECK (auth.uid() = user_id);

-- -----------------------------------------------------------------------------
-- Supabase Storage (run once in Storage UI or SQL editor)
-- Create a PRIVATE bucket named `resumes` with max file size 5 MB (PDF only).
-- -----------------------------------------------------------------------------
INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
VALUES ('resumes', 'resumes', FALSE, 5242880, ARRAY['application/pdf'])
ON CONFLICT (id) DO NOTHING;
