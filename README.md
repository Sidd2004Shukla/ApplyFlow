# AI Job Outreach Agent

A privacy-first, approval-first, multi-user job outreach assistant designed to run at **$0/month** on **Vercel Hobby** + **Supabase Free Tier** + **Gmail OAuth 2.0** + **Groq / Gemini free tiers (BYOK + fallback)**.

## Monorepo Structure (Phase 1)

```text
ai-job-outreach-agent/
├── api/
│   ├── index.py            # FastAPI serverless entrypoint (/api/health)
│   └── requirements.txt    # Python backend dependencies
├── frontend/               # React + TypeScript + Vite + Tailwind
├── supabase/
│   └── schema.sql          # All 11 tables + RLS + private `resumes` storage bucket
├── vercel.json             # Single-repo Vercel routing (/api/* -> FastAPI, SPA -> dist)
├── .env.example
└── .gitignore
```

## Phase Roadmap

- **Phase 1 (Complete):** Monorepo structure, `vercel.json`, `.env.example`, Supabase SQL schema (11 tables + RLS + private PDF storage bucket), FastAPI `/api/health` endpoint, React + Vite frontend shell.
- **Phase 2 (Next):** User auth, encrypted BYOK Groq/Gemini keys, Gmail OAuth 2.0 connect/reconnect flow (with Testing-mode 7-day expiry banner), and Settings page.
- **Phase 3:** Templates onboarding (`initial_outreach`, `follow_up`, `reply_ack`) + Multi-resume PDF upload to Supabase Storage with `{category_tag, short_skill_summary}`.
- **Phase 4:** Contact import (CSV/XLSX/paste) with validation & dedupe, token-saving smart resume-tag selection, draft generation & approval queue.
- **Phase 5:** Sending safeguards (daily cap, pacing, pause, dry-run, idempotency, opt-out), Gmail `POST /api/inbox/sync` (`X-CRON-SECRET`), reply classification, human-in-the-loop question queue, and dashboard.

## Local Setup (Phase 1)

### 1. Supabase
1. Create a free Supabase project.
2. Open the **SQL Editor** and run [`supabase/schema.sql`](supabase/schema.sql).
3. Copy your Project URL, `anon` key, and `service_role` key into `.env`.

### 2. Backend (`/api`)
```powershell
cd ai-job-outreach-agent\api
python -m venv .venv
.\.venv\Scripts\pip.exe install -r requirements.txt uvicorn[standard]
.\.venv\Scripts\uvicorn.exe index:app --reload --port 8000
```

Health check: `http://127.0.0.1:8000/api/health`

### 3. Frontend (`frontend/`)
```powershell
cd ai-job-outreach-agent\frontend
npm install
npm run dev
```

Open `http://localhost:5173`.
