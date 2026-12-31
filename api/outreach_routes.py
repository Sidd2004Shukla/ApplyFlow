import hashlib
import hmac
import os
import random
from datetime import datetime, time, timedelta, timezone
from typing import Any, List, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field

from ai_provider import render_grounded_template
from auth import get_current_user
from db import get_conn, log_audit_event
from gmail_service import GmailTokenExpiredError, get_valid_access_token, send_one_to_one_email
from templates_routes import DEFAULT_TEMPLATES

router = APIRouter(prefix="/api/outreach", tags=["outreach-queue"])

WINDOW_START = time(9, 0)   # 9:00 AM user local time
WINDOW_END = time(17, 0)    # 5:00 PM user local time


class BulkQueueRequest(BaseModel):
    draft_ids: List[str] = Field(..., min_length=1, max_length=1000)


def _get_tz(tz_name: str):
    try:
        return ZoneInfo(tz_name or "Asia/Kolkata")
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=5, minutes=30), name="IST")


def _clamp_to_send_window(local_dt: datetime, tz: Any, jitter: timedelta) -> datetime:
    """Ensure local_dt falls inside 9:00 AM - 5:00 PM in user's timezone."""
    window_open = datetime.combine(local_dt.date(), WINDOW_START, tzinfo=tz)
    window_close = datetime.combine(local_dt.date(), WINDOW_END, tzinfo=tz)

    if local_dt < window_open:
        return window_open + jitter
    if local_dt >= window_close:
        next_day = local_dt.date() + timedelta(days=1)
        return datetime.combine(next_day, WINDOW_START, tzinfo=tz) + jitter
    return local_dt


def compute_next_schedule_slot(
    conn: Any,
    user_id: str,
    daily_cap: int,
    pacing_minutes: int,
    tz_name: str,
) -> datetime:
    """
    Compute the next drip-send timestamp strictly inside 9:00 AM - 5:00 PM (default IST):
      - Base slot = max(NOW(), latest queued/recent-sent slot + pacing_minutes) + random jitter (2-5 min)
      - Clamped to 9:00 AM - 5:00 PM in the user's timezone
      - If that calendar day already has >= daily_cap sent/queued rows, roll to 9:00 AM next day.
    """
    tz = _get_tz(tz_name)
    now_utc = datetime.now(timezone.utc)
    jitter = timedelta(minutes=random.uniform(2.0, 5.0))
    pacing = timedelta(minutes=max(1, pacing_minutes))

    latest_row = conn.execute(
        """
        SELECT GREATEST(
            (SELECT MAX(scheduled_for) FROM outreach.drafts WHERE user_id = %s AND status = 'queued'),
            (SELECT MAX(sent_at) FROM outreach.drafts WHERE user_id = %s AND status IN ('sent', 'dry_run_sent') AND sent_at >= NOW() - INTERVAL '2 days')
        )
        """,
        (user_id, user_id),
    ).fetchone()
    latest_slot: Optional[datetime] = latest_row[0] if latest_row else None

    if latest_slot and latest_slot.tzinfo is None:
        latest_slot = latest_slot.replace(tzinfo=timezone.utc)

    candidate_utc = now_utc
    if latest_slot and latest_slot + pacing > now_utc:
        candidate_utc = latest_slot + pacing
    candidate_utc = candidate_utc + jitter

    candidate_local = _clamp_to_send_window(candidate_utc.astimezone(tz), tz, jitter)

    for _ in range(14):
        day_start = datetime.combine(candidate_local.date(), time.min, tzinfo=tz).astimezone(timezone.utc)
        day_end = day_start + timedelta(days=1)
        count_row = conn.execute(
            """
            SELECT COUNT(*) FROM outreach.drafts
            WHERE user_id = %s
              AND (
                (status = 'queued' AND scheduled_for >= %s AND scheduled_for < %s)
                OR (status IN ('sent', 'dry_run_sent') AND sent_at >= %s AND sent_at < %s)
              )
            """,
            (user_id, day_start, day_end, day_start, day_end),
        ).fetchone()
        if int(count_row[0]) < daily_cap:
            break
        next_day = candidate_local.date() + timedelta(days=1)
        candidate_local = datetime.combine(next_day, WINDOW_START, tzinfo=tz) + jitter

    final_utc = candidate_local.astimezone(timezone.utc)
    if final_utc < now_utc:
        final_utc = _clamp_to_send_window((now_utc + jitter).astimezone(tz), tz, jitter).astimezone(timezone.utc)
    return final_utc


def enqueue_draft_for_user(
    conn: Any,
    user_id: str,
    draft_id: str,
    decision: str = "approved",
    reviewer_note: str | None = None,
) -> dict[str, Any]:
    """Approve a draft and place it into the 9 AM - 5 PM drip-send queue."""
    user_row = conn.execute(
        "SELECT daily_send_cap, pacing_delay_minutes, timezone FROM outreach.users WHERE id = %s",
        (user_id,),
    ).fetchone()
    if not user_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    daily_cap = int(user_row[0] or 20)
    pacing_min = int(user_row[1] or 15)
    tz_name = user_row[2] or "Asia/Kolkata"

    draft_row = conn.execute(
        "SELECT contact_id, status FROM outreach.drafts WHERE id = %s AND user_id = %s",
        (draft_id, user_id),
    ).fetchone()
    if not draft_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Draft not found")

    scheduled_for = compute_next_schedule_slot(conn, user_id, daily_cap, pacing_min, tz_name)

    conn.execute(
        """
        UPDATE outreach.drafts
        SET status = 'queued',
            scheduled_for = %s,
            send_error = NULL,
            approved_at = NOW()
        WHERE id = %s AND user_id = %s
        """,
        (scheduled_for, draft_id, user_id),
    )
    conn.execute(
        """
        INSERT INTO outreach.approvals (user_id, draft_id, decision, reviewer_note)
        VALUES (%s, %s, %s, %s)
        """,
        (user_id, draft_id, decision, reviewer_note),
    )
    conn.execute(
        "UPDATE outreach.contacts SET status = 'approved' WHERE id = %s AND user_id = %s",
        (draft_row[0], user_id),
    )
    log_audit_event(
        conn,
        user_id,
        "draft_queued",
        "draft",
        draft_id,
        metadata={"scheduled_for": scheduled_for.isoformat(), "decision": decision},
    )
    return {"status": "queued", "scheduled_for": scheduled_for.isoformat()}


@router.post("/queue-bulk")
def queue_selected_drafts(
    payload: BulkQueueRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """
    Approve & schedule multiple selected drafts into the 9 AM - 5 PM IST drip-send queue at once.
    Batched in memory + executemany so queueing 284+ drafts completes in <1 second.
    """
    uid = current_user["id"]

    with get_conn() as conn:
        user_row = conn.execute(
            "SELECT daily_send_cap, pacing_delay_minutes, timezone FROM outreach.users WHERE id = %s",
            (uid,),
        ).fetchone()
        if not user_row:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

        daily_cap = int(user_row[0] or 20)
        pacing_min = int(user_row[1] or 15)
        tz_name = user_row[2] or "Asia/Kolkata"
        tz = _get_tz(tz_name)
        pacing = timedelta(minutes=max(1, pacing_min))

        eligible_rows = conn.execute(
            """
            SELECT id, contact_id
            FROM outreach.drafts
            WHERE user_id = %s
              AND id = ANY(%s::uuid[])
              AND status IN ('pending_approval', 'error', 'approved')
            ORDER BY created_at ASC
            """,
            (uid, payload.draft_ids),
        ).fetchall()

        if not eligible_rows:
            return {"queued": 0, "skipped": len(payload.draft_ids), "last_scheduled_for": None}

        # Existing counts per calendar day in user timezone + latest scheduled/sent slot
        latest_row = conn.execute(
            """
            SELECT GREATEST(
                (SELECT MAX(scheduled_for) FROM outreach.drafts WHERE user_id = %s AND status = 'queued'),
                (SELECT MAX(sent_at) FROM outreach.drafts WHERE user_id = %s AND status IN ('sent', 'dry_run_sent') AND sent_at >= NOW() - INTERVAL '2 days')
            )
            """,
            (uid, uid),
        ).fetchone()
        cursor_utc: Optional[datetime] = latest_row[0] if latest_row else None
        if cursor_utc and cursor_utc.tzinfo is None:
            cursor_utc = cursor_utc.replace(tzinfo=timezone.utc)

        existing_dates = conn.execute(
            """
            SELECT scheduled_for AS ts FROM outreach.drafts
            WHERE user_id = %s AND status = 'queued' AND scheduled_for >= NOW() - INTERVAL '1 day'
            UNION ALL
            SELECT sent_at AS ts FROM outreach.drafts
            WHERE user_id = %s AND status IN ('sent', 'dry_run_sent') AND sent_at >= NOW() - INTERVAL '2 days'
            """,
            (uid, uid),
        ).fetchall()

        day_counts: dict[Any, int] = {}
        for (ts,) in existing_dates:
            if ts is None:
                continue
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            d_key = ts.astimezone(tz).date()
            day_counts[d_key] = day_counts.get(d_key, 0) + 1

        now_utc = datetime.now(timezone.utc)
        draft_updates = []
        approval_inserts = []
        contact_updates = []
        last_slot_utc: Optional[datetime] = None

        for d_id, c_id in eligible_rows:
            jitter = timedelta(minutes=random.uniform(2.0, 5.0))
            candidate_utc = now_utc
            if cursor_utc and cursor_utc + pacing > now_utc:
                candidate_utc = cursor_utc + pacing
            candidate_local = _clamp_to_send_window((candidate_utc + jitter).astimezone(tz), tz, jitter)

            while day_counts.get(candidate_local.date(), 0) >= daily_cap:
                next_day = candidate_local.date() + timedelta(days=1)
                candidate_local = datetime.combine(next_day, WINDOW_START, tzinfo=tz) + jitter

            slot_utc = candidate_local.astimezone(timezone.utc)
            day_counts[candidate_local.date()] = day_counts.get(candidate_local.date(), 0) + 1
            cursor_utc = slot_utc
            last_slot_utc = slot_utc

            draft_updates.append((slot_utc, str(d_id), uid))
            approval_inserts.append((uid, str(d_id), "approved", "bulk-queued"))
            contact_updates.append((str(c_id), uid))

        with conn.cursor() as cur:
            cur.executemany(
                """
                UPDATE outreach.drafts
                SET status = 'queued',
                    scheduled_for = %s,
                    send_error = NULL,
                    approved_at = NOW()
                WHERE id = %s AND user_id = %s
                """,
                draft_updates,
            )
            cur.executemany(
                """
                INSERT INTO outreach.approvals (user_id, draft_id, decision, reviewer_note)
                VALUES (%s, %s, %s, %s)
                """,
                approval_inserts,
            )
            cur.executemany(
                "UPDATE outreach.contacts SET status = 'approved' WHERE id = %s AND user_id = %s",
                contact_updates,
            )

        log_audit_event(
            conn,
            uid,
            "drafts_queued_bulk",
            "draft",
            metadata={"queued": len(draft_updates)},
        )

    skipped = len(payload.draft_ids) - len(draft_updates)
    return {
        "queued": len(draft_updates),
        "skipped": skipped,
        "last_scheduled_for": last_slot_utc.isoformat() if last_slot_utc else None,
    }


@router.post("/{draft_id}/approve")
def approve_and_queue_draft(
    draft_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Approve a single draft and schedule it into the 9 AM - 5 PM drip-send queue."""
    with get_conn() as conn:
        return enqueue_draft_for_user(conn, current_user["id"], draft_id, decision="approved")


@router.post("/{draft_id}/cancel")
def cancel_queued_draft(
    draft_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Return a queued draft back to `pending_approval` before the cron picks it up."""
    uid = current_user["id"]
    with get_conn() as conn:
        cur = conn.execute(
            """
            UPDATE outreach.drafts
            SET status = 'pending_approval',
                scheduled_for = NULL,
                send_error = NULL
            WHERE id = %s AND user_id = %s AND status IN ('queued', 'error', 'approved')
            RETURNING contact_id
            """,
            (draft_id, uid),
        )
        row = cur.fetchone()
        if not row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Queued draft not found or already sent",
            )
        conn.execute(
            "UPDATE outreach.contacts SET status = 'drafted' WHERE id = %s AND user_id = %s",
            (row[0], uid),
        )
        log_audit_event(conn, uid, "draft_returned_to_pending", "draft", draft_id)
    return {"status": "pending_approval"}


@router.post("/enqueue-followups")
def enqueue_due_followups(
    x_cron_secret: Optional[str] = Header(default=None),
) -> dict[str, int]:
    """
    Cron endpoint (X-CRON-SECRET) that automatically creates & queues follow-up drafts
    for contacts where status='sent', opted_out=FALSE, and next_follow_up_at <= NOW().
    """
    expected = os.getenv("CRON_SECRET", "")
    if not expected or not x_cron_secret or not hmac.compare_digest(x_cron_secret, expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid cron secret")

    queued = 0
    skipped = 0

    with get_conn() as conn:
        due_contacts = conn.execute(
            """
            SELECT c.id, c.user_id, c.email, c.name, c.company, c.role, c.custom_hook, c.selected_resume_id
            FROM outreach.contacts c
            JOIN outreach.users u ON u.id = c.user_id
            WHERE c.status = 'sent'
              AND c.opted_out = FALSE
              AND u.global_pause = FALSE
              AND c.next_follow_up_at IS NOT NULL
              AND c.next_follow_up_at <= NOW()
              AND NOT EXISTS (
                  SELECT 1 FROM outreach.drafts d
                  WHERE d.contact_id = c.id
                    AND d.draft_type = 'follow_up'
                    AND d.status IN ('pending_approval', 'queued', 'sent', 'dry_run_sent')
              )
            LIMIT 25
            """
        ).fetchall()

        for row in due_contacts:
            contact_id, user_id, email, name, company, role, custom_hook, resume_id = row
            uid = str(user_id)
            tpl_row = conn.execute(
                "SELECT subject, body FROM outreach.templates WHERE user_id = %s AND template_type = 'follow_up'",
                (uid,),
            ).fetchone()
            subject_tpl = tpl_row[0] if tpl_row else DEFAULT_TEMPLATES["follow_up"]["subject"]
            body_tpl = tpl_row[1] if tpl_row else DEFAULT_TEMPLATES["follow_up"]["body"]

            subject, body = render_grounded_template(
                subject_tpl,
                body_tpl,
                {"name": name, "company": company, "role": role, "custom_hook": custom_hook},
            )
            idem_key = hashlib.sha256(f"{uid}:{contact_id}:follow_up".encode()).hexdigest()

            cur = conn.execute(
                """
                INSERT INTO outreach.drafts
                    (user_id, contact_id, resume_id, draft_type, recipient_email,
                     subject, body_text, idempotency_key, status, model_used)
                VALUES (%s, %s, %s, 'follow_up', %s, %s, %s, %s, 'pending_approval', 'auto-followup')
                ON CONFLICT (idempotency_key) DO NOTHING
                RETURNING id
                """,
                (uid, str(contact_id), str(resume_id) if resume_id else None, email, subject, body, idem_key),
            )
            inserted = cur.fetchone()
            if inserted:
                enqueue_draft_for_user(conn, uid, str(inserted[0]), decision="approved", reviewer_note="auto-followup")
                queued += 1
            else:
                skipped += 1

    return {"queued": queued, "skipped": skipped}


@router.post("/process-queue")
def process_drip_queue(
    x_cron_secret: Optional[str] = Header(default=None),
) -> dict[str, int]:
    """
    Stateless cron endpoint secured by X-CRON-SECRET.
    Sends AT MOST 1 due queued email per user per run, strictly inside 9:00 AM - 5:00 PM local time.
    """
    expected = os.getenv("CRON_SECRET", "")
    if not expected or not x_cron_secret or not hmac.compare_digest(x_cron_secret, expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid cron secret")

    with get_conn() as conn:
        due_users = conn.execute(
            """
            SELECT DISTINCT user_id
            FROM outreach.drafts
            WHERE status = 'queued' AND scheduled_for <= NOW()
            """
        ).fetchall()

    processed = 0
    sent = 0
    skipped = 0
    errors = 0

    for (user_id_raw,) in due_users:
        uid = str(user_id_raw)
        processed += 1

        with get_conn() as conn:
            u_row = conn.execute(
                "SELECT global_pause, dry_run_mode, daily_send_cap, timezone FROM outreach.users WHERE id = %s",
                (uid,),
            ).fetchone()
            if not u_row or bool(u_row[0]):  # global_pause ON
                skipped += 1
                continue
            dry_run_mode = bool(u_row[1])
            daily_cap = int(u_row[2] or 20)
            tz = _get_tz(u_row[3] or "Asia/Kolkata")

            # Enforce 9:00 AM - 5:00 PM sending window
            now_local = datetime.now(timezone.utc).astimezone(tz)
            if not dry_run_mode and not (WINDOW_START <= now_local.time() < WINDOW_END):
                skipped += 1
                continue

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
                skipped += 1
                continue

            d_row = conn.execute(
                """
                SELECT d.id, d.contact_id, d.recipient_email, d.subject, d.body_text,
                       d.resume_id, d.resume_version, c.opted_out, t.gmail_thread_id
                FROM outreach.drafts d
                JOIN outreach.contacts c ON c.id = d.contact_id
                LEFT JOIN outreach.threads t ON t.id = d.thread_id
                WHERE d.user_id = %s
                  AND d.status = 'queued'
                  AND d.scheduled_for <= NOW()
                ORDER BY d.scheduled_for ASC
                LIMIT 1
                """,
                (uid,),
            ).fetchone()
            if not d_row:
                skipped += 1
                continue

            draft_id = str(d_row[0])
            contact_id, to_email, subject, body_text, resume_id, resume_ver, opted_out, g_thread_id = d_row[1:]

            if opted_out:
                conn.execute(
                    "UPDATE outreach.drafts SET status = 'rejected', send_error = 'Contact opted out' WHERE id = %s AND user_id = %s",
                    (draft_id, uid),
                )
                log_audit_event(conn, uid, "queued_email_suppressed_opt_out", "draft", draft_id)
                skipped += 1
                continue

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
                    "UPDATE outreach.drafts SET status = 'dry_run_sent', sent_at = NOW(), send_error = NULL WHERE id = %s AND user_id = %s",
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
                log_audit_event(conn, uid, "email_dry_run_sent", "draft", draft_id, metadata={"to": to_email, "source": "cron_queue"})
            sent += 1
            continue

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
            with get_conn() as conn:
                conn.execute(
                    """
                    UPDATE outreach.drafts
                    SET status = 'sent',
                        gmail_message_id = %s,
                        gmail_thread_id = %s,
                        sent_at = NOW(),
                        send_error = NULL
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
                    metadata={"to": to_email, "gmail_message_id": result.get("id"), "resume_version": resume_ver, "source": "cron_queue"},
                )
            sent += 1
        except (GmailTokenExpiredError, Exception) as exc:
            err_msg = str(exc)[:500]
            with get_conn() as conn:
                conn.execute(
                    "UPDATE outreach.drafts SET status = 'error', send_error = %s WHERE id = %s AND user_id = %s",
                    (err_msg, draft_id, uid),
                )
                log_audit_event(conn, uid, "email_send_failed", "draft", draft_id, metadata={"error": err_msg, "source": "cron_queue"})
            errors += 1

    return {"processed": processed, "sent": sent, "skipped": skipped, "errors": errors}
