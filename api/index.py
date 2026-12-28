"""Vercel serverless FastAPI entrypoint for AI Job Outreach Agent."""

import os
import sys
from pathlib import Path

# Ensure sibling modules in `api/` are importable on both Vercel and local uvicorn
_API_DIR = str(Path(__file__).resolve().parent)
if _API_DIR not in sys.path:
    sys.path.insert(0, _API_DIR)

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from config import get_settings
from auth import router as auth_router
from settings_routes import router as settings_router
from gmail_oauth import router as gmail_oauth_router
from templates_routes import router as templates_router
from resumes_routes import router as resumes_router
from contacts_routes import router as contacts_router
from drafts_routes import router as drafts_router
from inbox_routes import router as inbox_router
from dashboard_routes import router as dashboard_router
from outreach_routes import router as outreach_router

settings = get_settings()

app = FastAPI(
    title="AI Job Outreach Agent API",
    version="0.2.0",
    description="Privacy-first, approval-first multi-user job outreach assistant.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(settings_router)
app.include_router(gmail_oauth_router)
app.include_router(templates_router)
app.include_router(resumes_router)
app.include_router(contacts_router)
app.include_router(drafts_router)
app.include_router(inbox_router)
app.include_router(dashboard_router)
app.include_router(outreach_router)


@app.get("/api/health")
def health_check() -> dict[str, object]:
    """Health check reporting service status and env readiness (never exposes secrets)."""
    return {
        "status": "ok",
        "service": "ai-job-outreach-agent",
        "version": "0.2.0",
        "phase": 2,
        "configured": {
            "neon_postgres": bool(os.getenv("DATABASE_URL")),
            "upstash_redis": bool(
                os.getenv("UPSTASH_REDIS_REST_URL") and os.getenv("UPSTASH_REDIS_REST_TOKEN")
            ),
            "gemini": bool(os.getenv("GEMINI_API_KEY")),
            "openrouter": bool(os.getenv("OPENROUTER_API_KEY")),
            "gmail_oauth": bool(os.getenv("GOOGLE_CLIENT_ID") and os.getenv("GOOGLE_CLIENT_SECRET")),
            "encryption": bool(os.getenv("KEY_ENCRYPTION_SECRET")),
            "cron_secret": bool(os.getenv("CRON_SECRET")),
        },
    }


# ---------------------------------------------------------------------------
# Serve built React/Vite SPA from `api/static` (populated during Vercel build)
# ---------------------------------------------------------------------------
_STATIC_DIR = Path(__file__).resolve().parent / "static"
if not _STATIC_DIR.exists():
    _ALT_DIST = Path(__file__).resolve().parents[1] / "frontend" / "dist"
    if _ALT_DIST.exists():
        _STATIC_DIR = _ALT_DIST

if (_STATIC_DIR / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(_STATIC_DIR / "assets")), name="assets")


@app.get("/", include_in_schema=False)
def serve_spa_root() -> FileResponse:
    index_file = _STATIC_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="Frontend build not found")
    return FileResponse(
        str(index_file),
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


@app.get("/{full_path:path}", include_in_schema=False)
def serve_spa_fallback(full_path: str) -> FileResponse:
    if full_path.startswith("api/"):
        raise HTTPException(status_code=404, detail="Not Found")
    candidate = (_STATIC_DIR / full_path).resolve()
    if candidate.is_file() and str(candidate).startswith(str(_STATIC_DIR.resolve())):
        return FileResponse(str(candidate))
    index_file = _STATIC_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="Frontend build not found")
    return FileResponse(
        str(index_file),
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )
