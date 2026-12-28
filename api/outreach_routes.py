import hmac
import os
import random
from datetime import datetime, time, timedelta, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Header, HTTPException, status

from auth import get_current_user
from db import get_conn, log_audit_event
from gmail_service import GmailTokenExpiredError, get_valid_access_token, send_one_to_one_email

router = APIRouter(prefix="/api/outreach", tags=["outreach-queue"])


def _get_tz(tz_name: str):
    try:
        return ZoneInfo(tz_name or "Asia/Kolkata")
    except ZoneInfoNotFoundError:
        # Safe fallback for IST (+05:30) if OS tzdata is absent
        return timezone(timedelta(hours=5, minutes=30), name="IST")


def compute_next_schedule_slot(
    conn: Any,
    user_id: str,
    daily_cap: int,
    pacing_minutes: int,
    tz_name: str,
) -> datetime:
    """
    Compute the next drip-send timestamp:
      - Base slot = max(NOW(), latest queued/today-sent slot + pacing_minutes) + random jitter (2-5 min)
      - If that calendar day already has >= daily_cap sent/queued rows, roll to 9:30 AM next day in user tz.
    """
    tz = _get_tz(tz_name)
    now_utc = datetime.now(timezone.utc)
    now_local = now_utc.astimezone(tz)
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
    candidate_local = candidate_utc.astimezone(tz)

    # Check calendar-day cap in user's timezone (up to 7 days rollover safety bound)
    for _ in range(7):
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
        candidate_local = datetime.combine(next_day, time(9, 30), tzinfo=tz) + jitter

    # Ensure never in the past
    final_utc = candidate_local.astimezone(timezone.utc)
    if final_utc < now_utc:
        final_utc = now_utc + jitter
    return final_utc


def enqueue_draft_for_user(conn: Any, user_id: str, draft_id: str, decision: str = "approved", reviewer_note: str | None = None) -> dict[str, Any]:
    """Approve a draft and place it into the scheduled drip-send queue."""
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


@router.post("/{draft_id}/approve")
def approve_and_queue_draft(
    draft_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Approve a draft and schedule it into the drip-send queue (does NOT send immediately)."""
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


@router.post("/process-queue")
def process_drip_queue(
    x_cron_secret: Optional[str] = Header(default=None),
) -> dict[str, int]:
    """
    Stateless cron endpoint secured by X-CRON-SECRET.
    Sends AT MOST 1 due queued email per user per run to protect Vercel timeouts & Gmail deliverability.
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
                "SELECT global_pause, dry_run_mode, daily_send_cap FROM outreach.users WHERE id = %s",
                (uid,),
            ).fetchone()
            if not u_row or bool(u_row[0]):  # global_pause ON
                skipped += 1
                continue
            dry_run_mode = bool(u_row[1])
            daily_cap = int(u_row[2] or 20)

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
