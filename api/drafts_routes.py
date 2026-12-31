import hashlib
from typing import Any, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from ai_provider import render_grounded_template, select_resume_tag
from auth import get_current_user
from db import get_conn, log_audit_event
from gmail_service import GmailTokenExpiredError, get_valid_access_token, send_one_to_one_email
from outreach_routes import enqueue_draft_for_user
from templates_routes import DEFAULT_TEMPLATES

router = APIRouter(prefix="/api/drafts", tags=["drafts"])


class GenerateDraftsRequest(BaseModel):
    contact_ids: List[str] = Field(..., min_length=1, max_length=1000)
    draft_type: Literal["initial_outreach", "follow_up"] = "initial_outreach"


class UpdateDraftRequest(BaseModel):
    subject: Optional[str] = Field(default=None, min_length=1, max_length=250)
    body_text: Optional[str] = Field(default=None, min_length=1, max_length=10000)
    resume_id: Optional[str] = None


class DraftDecisionRequest(BaseModel):
    decision: Literal["approved", "edited_and_approved", "rejected"]
    reviewer_note: Optional[str] = Field(default=None, max_length=500)


@router.get("")
def list_drafts(
    draft_status: Optional[str] = Query(default=None, alias="status"),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    clauses = ["d.user_id = %s"]
    params: List[Any] = [current_user["id"]]
    if draft_status:
        clauses.append("d.status = %s")
        params.append(draft_status)

    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT d.id, d.contact_id, d.draft_type, d.recipient_email, d.subject, d.body_text,
                   d.status, d.model_used, d.resume_id, d.resume_version,
                   d.approved_at, d.sent_at, d.error_message, d.created_at,
                   d.scheduled_for, d.send_error,
                   c.name AS contact_name, c.company AS contact_company, c.role AS contact_role,
                   r.label AS resume_label, r.category_tag AS resume_tag
            FROM outreach.drafts d
            JOIN outreach.contacts c ON c.id = d.contact_id
            LEFT JOIN outreach.resumes r ON r.id = d.resume_id
            WHERE {' AND '.join(clauses)}
            ORDER BY (d.status = 'queued') DESC, d.scheduled_for ASC NULLS LAST, d.created_at DESC
            LIMIT 1000
            """,
            tuple(params),
        ).fetchall()

        cap_row = conn.execute(
            "SELECT daily_send_cap FROM outreach.users WHERE id = %s", (current_user["id"],)
        ).fetchone()
        daily_cap = int(cap_row[0] or 20) if cap_row else 20

        sent_today = conn.execute(
            """
            SELECT COUNT(*) FROM outreach.drafts
            WHERE user_id = %s
              AND status IN ('sent', 'dry_run_sent')
              AND sent_at >= DATE_TRUNC('day', NOW())
            """,
            (current_user["id"],),
        ).fetchone()[0]

        queued_count = conn.execute(
            "SELECT COUNT(*) FROM outreach.drafts WHERE user_id = %s AND status = 'queued'",
            (current_user["id"],),
        ).fetchone()[0]

    return {
        "daily_usage": {
            "sent_today": int(sent_today),
            "queued_count": int(queued_count),
            "daily_cap": daily_cap,
        },
        "items": [
            {
                "id": str(r[0]),
                "contact_id": str(r[1]),
                "draft_type": r[2],
                "recipient_email": r[3],
                "subject": r[4],
                "body_text": r[5],
                "status": r[6],
                "model_used": r[7],
                "resume_id": str(r[8]) if r[8] else None,
                "resume_version": r[9],
                "approved_at": r[10].isoformat() if r[10] else None,
                "sent_at": r[11].isoformat() if r[11] else None,
                "error_message": r[12] or r[15],
                "created_at": r[13].isoformat() if r[13] else None,
                "scheduled_for": r[14].isoformat() if r[14] else None,
                "send_error": r[15],
                "contact_name": r[16],
                "contact_company": r[17],
                "contact_role": r[18],
                "resume_label": r[19],
                "resume_tag": r[20],
            }
            for r in rows
        ]
    }


@router.post("/generate", status_code=status.HTTP_201_CREATED)
def generate_drafts(
    payload: GenerateDraftsRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    with get_conn() as conn:
        tpl_row = conn.execute(
            """
            SELECT subject, body
            FROM outreach.templates
            WHERE user_id = %s AND template_type = %s
            """,
            (current_user["id"], payload.draft_type),
        ).fetchone()
        if tpl_row:
            subject_tpl, body_tpl = tpl_row[0], tpl_row[1]
        else:
            subject_tpl = DEFAULT_TEMPLATES[payload.draft_type]["subject"]
            body_tpl = DEFAULT_TEMPLATES[payload.draft_type]["body"]

        resume_rows = conn.execute(
            """
            SELECT id, label, category_tag, short_skill_summary, version, is_default
            FROM outreach.resumes
            WHERE user_id = %s
            ORDER BY is_default DESC, version DESC
            """,
            (current_user["id"],),
        ).fetchall()
        resumes = [
            {
                "id": str(r[0]),
                "label": r[1],
                "category_tag": r[2],
                "short_skill_summary": r[3],
                "version": int(r[4]),
                "is_default": bool(r[5]),
            }
            for r in resume_rows
        ]

        contact_rows = conn.execute(
            """
            SELECT id, email, name, company, role, custom_hook, notes, selected_resume_tag, opted_out
            FROM outreach.contacts
            WHERE user_id = %s AND id = ANY(%s::uuid[])
            """,
            (current_user["id"], payload.contact_ids),
        ).fetchall()

    draft_rows_to_insert = []
    contact_updates = []
    skipped = 0

    for c in contact_rows:
        contact_id = str(c[0])
        if c[8]:  # opted_out
            skipped += 1
            continue

        contact = {
            "email": c[1],
            "name": c[2],
            "company": c[3],
            "role": c[4],
            "custom_hook": c[5],
            "notes": c[6],
        }

        chosen_tag = c[7]
        model_used = "manual-tag"
        has_context = bool(
            (contact["role"] or "").strip()
            or (contact["notes"] or "").strip()
            or (contact["custom_hook"] or "").strip()
        )

        if not chosen_tag and resumes:
            if len(resumes) == 1 or not has_context:
                default_r = next((r for r in resumes if r["is_default"]), resumes[0])
                chosen_tag = default_r["category_tag"]
                model_used = "default-resume"
            else:
                chosen_tag, model_used = select_resume_tag(
                    user_id=current_user["id"],
                    role=contact["role"] or "",
                    company=contact["company"] or "",
                    notes=f"{contact['custom_hook'] or ''} {contact['notes'] or ''}",
                    resumes=resumes,
                )

        matched_resume = next(
            (r for r in resumes if r["category_tag"] == chosen_tag),
            resumes[0] if resumes else None,
        )

        subject, body = render_grounded_template(subject_tpl, body_tpl, contact)
        idem_raw = f"{current_user['id']}:{contact_id}:{payload.draft_type}:{hashlib.sha256(body.encode()).hexdigest()[:12]}"
        idempotency_key = hashlib.sha256(idem_raw.encode()).hexdigest()

        draft_rows_to_insert.append(
            (
                current_user["id"],
                contact_id,
                matched_resume["id"] if matched_resume else None,
                matched_resume["version"] if matched_resume else None,
                payload.draft_type,
                contact["email"],
                subject,
                body,
                idempotency_key,
                model_used,
            )
        )
        contact_updates.append(
            (
                matched_resume["category_tag"] if matched_resume else chosen_tag,
                matched_resume["id"] if matched_resume else None,
                contact_id,
                current_user["id"],
            )
        )

    created = 0
    with get_conn() as conn:
        if draft_rows_to_insert:
            before_count = conn.execute(
                "SELECT COUNT(*) FROM outreach.drafts WHERE user_id = %s",
                (current_user["id"],),
            ).fetchone()[0]

            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO outreach.drafts
                        (user_id, contact_id, resume_id, resume_version, draft_type,
                         recipient_email, subject, body_text, idempotency_key, status, model_used)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending_approval', %s)
                    ON CONFLICT (idempotency_key) DO NOTHING
                    """,
                    draft_rows_to_insert,
                )
                cur.executemany(
                    """
                    UPDATE outreach.contacts
                    SET selected_resume_tag = %s,
                        selected_resume_id = %s,
                        status = CASE WHEN status = 'new' THEN 'drafted' ELSE status END
                    WHERE id = %s AND user_id = %s
                    """,
                    contact_updates,
                )

            after_count = conn.execute(
                "SELECT COUNT(*) FROM outreach.drafts WHERE user_id = %s",
                (current_user["id"],),
            ).fetchone()[0]
            created = int(after_count) - int(before_count)
            skipped += len(draft_rows_to_insert) - created

            log_audit_event(
                conn,
                current_user["id"],
                "drafts_generated_bulk",
                "draft",
                metadata={"created": created, "skipped": skipped},
            )

    return {"created": created, "skipped": skipped}


@router.patch("/{draft_id}")
def update_draft(
    draft_id: str,
    payload: UpdateDraftRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, bool]:
    updates = []
    params: List[Any] = []
    if payload.subject is not None:
        updates.append("subject = %s")
        params.append(payload.subject.strip())
    if payload.body_text is not None:
        updates.append("body_text = %s")
        params.append(payload.body_text.strip())
    if payload.resume_id is not None:
        updates.append("resume_id = %s")
        params.append(payload.resume_id)

    with get_conn() as conn:
        if updates:
            params.extend([draft_id, current_user["id"]])
            cur = conn.execute(
                f"UPDATE outreach.drafts SET {', '.join(updates)} WHERE id = %s AND user_id = %s",
                tuple(params),
            )
            if cur.rowcount == 0:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Draft not found")
    return {"updated": True}


@router.post("/{draft_id}/decision")
def decide_draft(
    draft_id: str,
    payload: DraftDecisionRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    if payload.decision == "rejected":
        with get_conn() as conn:
            row = conn.execute(
                "SELECT contact_id FROM outreach.drafts WHERE id = %s AND user_id = %s",
                (draft_id, current_user["id"]),
            ).fetchone()
            if not row:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Draft not found")

            conn.execute(
                "UPDATE outreach.drafts SET status = 'rejected', scheduled_for = NULL WHERE id = %s AND user_id = %s",
                (draft_id, current_user["id"]),
            )
            conn.execute(
                """
                INSERT INTO outreach.approvals (user_id, draft_id, decision, reviewer_note)
                VALUES (%s, %s, %s, %s)
                """,
                (current_user["id"], draft_id, payload.decision, payload.reviewer_note),
            )
            log_audit_event(conn, current_user["id"], "draft_rejected", "draft", draft_id)
        return {"status": "rejected"}

    # Approving schedules the draft into the drip-send queue instead of immediate sending
    with get_conn() as conn:
        return enqueue_draft_for_user(
            conn,
            current_user["id"],
            draft_id,
            decision=payload.decision,
            reviewer_note=payload.reviewer_note,
        )


@router.post("/{draft_id}/send")
def send_approved_draft(
    draft_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Dispatch a strictly APPROVED one-to-one draft with full safeguards:
      - Must be approved (never sends pending_approval)
      - Contact must not be opted_out
      - Respects global_pause switch and daily_send_cap
      - Supports dry_run_mode (logs dry_run_sent without dispatching)
      - Attaches matched resume PDF from outreach.resume_files
    """
    uid = current_user["id"]
    with get_conn() as conn:
        user_row = conn.execute(
            "SELECT global_pause, dry_run_mode, daily_send_cap FROM outreach.users WHERE id = %s",
            (uid,),
        ).fetchone()
        if not user_row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
        global_pause, dry_run_mode, daily_cap = bool(user_row[0]), bool(user_row[1]), int(user_row[2])

        if global_pause:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Global pause switch is ON. Disable it in Settings before sending.",
            )

        sent_today = conn.execute(
            """
            SELECT COUNT(*) FROM outreach.drafts
            WHERE user_id = %s
              AND status IN ('sent', 'dry_run_sent')
              AND sent_at >= DATE_TRUNC('day', NOW())
            """,
            (uid,),
        ).fetchone()[0]
        if int(sent_today) >= daily_cap:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Daily send cap reached ({daily_cap}/day).",
            )

        draft_row = conn.execute(
            """
            SELECT d.contact_id, d.recipient_email, d.subject, d.body_text, d.status,
                   d.resume_id, d.resume_version, c.opted_out, t.gmail_thread_id
            FROM outreach.drafts d
            JOIN outreach.contacts c ON c.id = d.contact_id
            LEFT JOIN outreach.threads t ON t.id = d.thread_id
            WHERE d.id = %s AND d.user_id = %s
            """,
            (draft_id, uid),
        ).fetchone()
        if not draft_row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Draft not found")

        contact_id, to_email, subject, body_text, d_status, resume_id, resume_ver, opted_out, g_thread_id = draft_row
        if opted_out:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Contact has opted out. Outbound send blocked.",
            )
        if d_status != "approved":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Draft must be approved before sending (current status: {d_status}).",
            )

        attachment = None
        if resume_id:
            r_row = conn.execute(
                """
                SELECT r.original_filename, f.content
                FROM outreach.resumes r
                JOIN outreach.resume_files f ON f.resume_id = r.id
                WHERE r.id = %s AND r.user_id = %s
                """,
                (resume_id, uid),
            ).fetchone()
            if r_row:
                attachment = (r_row[0], bytes(r_row[1]))

    if dry_run_mode:
        with get_conn() as conn:
            conn.execute(
                "UPDATE outreach.drafts SET status = 'dry_run_sent', sent_at = NOW() WHERE id = %s AND user_id = %s",
                (draft_id, uid),
            )
            conn.execute(
                """
                UPDATE outreach.contacts
                SET status = 'sent', last_contacted_at = NOW(), next_follow_up_at = NOW() + INTERVAL '5 days'
                WHERE id = %s AND user_id = %s
                """,
                (contact_id, uid),
            )
            log_audit_event(
                conn,
                uid,
                "email_dry_run_sent",
                "draft",
                draft_id,
                metadata={"to": to_email, "resume_version": resume_ver, "has_pdf": bool(attachment)},
            )
        return {"status": "dry_run_sent", "dry_run": True}

    try:
        access_token = get_valid_access_token(uid)
        result = send_one_to_one_email(
            access_token=access_token,
            to_email=to_email,
            subject=subject,
            body_text=body_text,
            attachment=attachment,
            gmail_thread_id=g_thread_id,
        )
    except GmailTokenExpiredError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
    except Exception as exc:
        with get_conn() as conn:
            conn.execute(
                "UPDATE outreach.drafts SET status = 'failed', error_message = %s WHERE id = %s AND user_id = %s",
                (str(exc)[:500], draft_id, uid),
            )
            log_audit_event(conn, uid, "email_send_failed", "draft", draft_id, metadata={"error": str(exc)[:300]})
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc

    with get_conn() as conn:
        conn.execute(
            """
            UPDATE outreach.drafts
            SET status = 'sent',
                gmail_message_id = %s,
                gmail_thread_id = %s,
                sent_at = NOW()
            WHERE id = %s AND user_id = %s
            """,
            (result.get("id"), result.get("threadId"), draft_id, uid),
        )
        conn.execute(
            """
            UPDATE outreach.contacts
            SET status = 'sent', last_contacted_at = NOW(), next_follow_up_at = NOW() + INTERVAL '5 days'
            WHERE id = %s AND user_id = %s
            """,
            (contact_id, uid),
        )
        log_audit_event(
            conn,
            uid,
            "email_sent",
            "draft",
            draft_id,
            metadata={
                "to": to_email,
                "gmail_message_id": result.get("id"),
                "resume_version": resume_ver,
            },
        )
    return {"status": "sent", "dry_run": False, "gmail_message_id": result.get("id")}
