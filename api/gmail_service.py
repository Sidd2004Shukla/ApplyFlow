import base64
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any, Optional, Tuple

import httpx

from crypto import decrypt_secret, encrypt_secret
from db import get_conn, log_audit_event
from config import get_settings


class GmailTokenExpiredError(RuntimeError):
    """Raised when a user's Testing-mode OAuth refresh token has expired (invalid_grant)."""


def get_valid_access_token(user_id: str) -> str:
    """
    Decrypt and return a valid Gmail access token, refreshing if expired.
    Marks `gmail_needs_reconnect = TRUE` on invalid_grant.
    """
    settings = get_settings()
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT gmail_access_token_enc, gmail_refresh_token_enc, gmail_token_expiry
            FROM outreach.users
            WHERE id = %s AND gmail_connected = TRUE
            """,
            (user_id,),
        ).fetchone()

    if not row or not row[0]:
        raise GmailTokenExpiredError("Gmail is not connected")

    access_token = decrypt_secret(row[0])
    refresh_token = decrypt_secret(row[1]) if row[1] else None
    expiry: Optional[datetime] = row[2]

    now = datetime.now(timezone.utc)
    if expiry and expiry > now + timedelta(minutes=2):
        return access_token

    if not refresh_token:
        return access_token

    with httpx.Client(timeout=15.0) as client:
        resp = client.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )

    if resp.status_code != 200:
        err_text = resp.text.lower()
        if "invalid_grant" in err_text or resp.status_code in (400, 401):
            with get_conn() as conn:
                conn.execute(
                    "UPDATE outreach.users SET gmail_needs_reconnect = TRUE WHERE id = %s",
                    (user_id,),
                )
                conn.execute(
                    """
                    UPDATE outreach.sync_state
                    SET last_status = 'token_expired', last_error = 'Gmail refresh token expired'
                    WHERE user_id = %s
                    """,
                    (user_id,),
                )
                log_audit_event(conn, user_id, "token_expired", "user", user_id)
            raise GmailTokenExpiredError("Gmail refresh token expired. Please reconnect Gmail.")
        raise RuntimeError(f"Failed to refresh Gmail token (HTTP {resp.status_code})")

    data = resp.json()
    new_access = data["access_token"]
    new_expiry = now + timedelta(seconds=int(data.get("expires_in", 3600)))

    with get_conn() as conn:
        conn.execute(
            """
            UPDATE outreach.users
            SET gmail_access_token_enc = %s,
                gmail_token_expiry = %s,
                gmail_needs_reconnect = FALSE
            WHERE id = %s
            """,
            (encrypt_secret(new_access), new_expiry, user_id),
        )
    return new_access


def send_one_to_one_email(
    access_token: str,
    to_email: str,
    subject: str,
    body_text: str,
    attachment: Optional[Tuple[str, bytes]] = None,
    gmail_thread_id: Optional[str] = None,
) -> dict[str, Any]:
    """Send a strictly one-to-one email (no CC/BCC) via Gmail API."""
    msg = EmailMessage()
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body_text)

    if attachment:
        filename, pdf_bytes = attachment
        msg.add_attachment(
            pdf_bytes,
            maintype="application",
            subtype="pdf",
            filename=filename,
        )

    raw_b64 = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
    payload: dict[str, Any] = {"raw": raw_b64}
    if gmail_thread_id:
        payload["threadId"] = gmail_thread_id

    with httpx.Client(timeout=20.0) as client:
        resp = client.post(
            "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
            headers={"Authorization": f"Bearer {access_token}"},
            json=payload,
        )
    if resp.status_code not in (200, 201):
        raise RuntimeError(f"Gmail send failed (HTTP {resp.status_code}): {resp.text[:300]}")
    return resp.json()
