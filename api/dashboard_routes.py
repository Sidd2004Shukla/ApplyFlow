from typing import Any

from fastapi import APIRouter, Depends

from auth import get_current_user
from db import get_conn

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("/stats")
def get_dashboard_stats(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    uid = current_user["id"]
    with get_conn() as conn:
        contacts = conn.execute(
            "SELECT COUNT(*) FROM outreach.contacts WHERE user_id = %s", (uid,)
        ).fetchone()[0]
        drafts_pending = conn.execute(
            "SELECT COUNT(*) FROM outreach.drafts WHERE user_id = %s AND status = 'pending_approval'",
            (uid,),
        ).fetchone()[0]
        approved = conn.execute(
            "SELECT COUNT(*) FROM outreach.drafts WHERE user_id = %s AND status = 'approved'",
            (uid,),
        ).fetchone()[0]
        sent = conn.execute(
            "SELECT COUNT(*) FROM outreach.drafts WHERE user_id = %s AND status IN ('sent', 'dry_run_sent')",
            (uid,),
        ).fetchone()[0]
        replies = conn.execute(
            "SELECT COUNT(*) FROM outreach.threads WHERE user_id = %s", (uid,)
        ).fetchone()[0]
        needs_input = conn.execute(
            "SELECT COUNT(*) FROM outreach.user_questions WHERE user_id = %s AND status = 'pending'",
            (uid,),
        ).fetchone()[0]
        follow_ups_due = conn.execute(
            """
            SELECT COUNT(*) FROM outreach.contacts
            WHERE user_id = %s AND NOT opted_out
              AND next_follow_up_at IS NOT NULL AND next_follow_up_at <= NOW()
            """,
            (uid,),
        ).fetchone()[0]
        errors = conn.execute(
            "SELECT COUNT(*) FROM outreach.drafts WHERE user_id = %s AND status = 'failed'",
            (uid,),
        ).fetchone()[0]

    return {
        "contacts": int(contacts),
        "drafts_pending": int(drafts_pending),
        "approved": int(approved),
        "sent": int(sent),
        "replies": int(replies),
        "needs_input": int(needs_input),
        "follow_ups_due": int(follow_ups_due),
        "errors": int(errors),
    }


@router.get("/audit")
def get_audit_events(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, event_type, entity_type, entity_id, model_used, metadata, created_at
            FROM outreach.audit_events
            WHERE user_id = %s
            ORDER BY created_at DESC
            LIMIT 100
            """,
            (current_user["id"],),
        ).fetchall()

    return {
        "items": [
            {
                "id": r[0],
                "event_type": r[1],
                "entity_type": r[2],
                "entity_id": r[3],
                "model_used": r[4],
                "metadata": r[5] or {},
                "created_at": r[6].isoformat() if r[6] else None,
            }
            for r in rows
        ]
    }


@router.get("/export")
def export_user_data(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    """Export the authenticated user's contacts, drafts, and audit log (never exports secrets)."""
    uid = current_user["id"]
    with get_conn() as conn:
        contacts = conn.execute(
            "SELECT email, name, company, role, source, selected_resume_tag, status, opted_out FROM outreach.contacts WHERE user_id = %s",
            (uid,),
        ).fetchall()
        drafts = conn.execute(
            "SELECT recipient_email, subject, draft_type, status, model_used, sent_at FROM outreach.drafts WHERE user_id = %s",
            (uid,),
        ).fetchall()

    return {
        "contacts": [
            {
                "email": r[0],
                "name": r[1],
                "company": r[2],
                "role": r[3],
                "source": r[4],
                "selected_resume_tag": r[5],
                "status": r[6],
                "opted_out": bool(r[7]),
            }
            for r in contacts
        ],
        "drafts": [
            {
                "recipient_email": r[0],
                "subject": r[1],
                "draft_type": r[2],
                "status": r[3],
                "model_used": r[4],
                "sent_at": r[5].isoformat() if r[5] else None,
            }
            for r in drafts
        ],
    }
