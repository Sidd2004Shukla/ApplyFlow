from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import RedirectResponse

from auth import create_access_token, decode_token, get_current_user
from config import get_settings
from crypto import encrypt_secret
from db import get_conn, log_audit_event

router = APIRouter(prefix="/api/auth/gmail", tags=["gmail-oauth"])

GMAIL_SCOPES = [
    "openid",
    "email",
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.modify",
]


@router.get("/connect")
def gmail_connect(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, str]:
    """Return a Google OAuth 2.0 consent URL with a signed state token."""
    settings = get_settings()
    if not settings.google_client_id or not settings.google_client_secret:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google OAuth credentials (GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET) are not configured yet.",
        )

    state_token = create_access_token(
        user_id=current_user["id"],
        email=current_user["email"],
        purpose="gmail_oauth_state",
        ttl_minutes=15,
    )

    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": " ".join(GMAIL_SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state_token,
    }
    return {"auth_url": f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}"}


@router.get("/callback")
def gmail_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
) -> RedirectResponse:
    """Exchange OAuth code for tokens, encrypt with Fernet, and redirect back to frontend."""
    settings = get_settings()
    if error or not code or not state:
        reason = error or "missing_code_or_state"
        return RedirectResponse(url=f"{settings.frontend_url}/?gmail=error&reason={reason}")

    try:
        state_payload = decode_token(state, expected_purpose="gmail_oauth_state")
    except HTTPException:
        return RedirectResponse(url=f"{settings.frontend_url}/?gmail=error&reason=invalid_state")

    user_id = state_payload.get("sub")
    if not user_id:
        return RedirectResponse(url=f"{settings.frontend_url}/?gmail=error&reason=invalid_user")

    try:
        with httpx.Client(timeout=15.0) as client:
            token_resp = client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "code": code,
                    "client_id": settings.google_client_id,
                    "client_secret": settings.google_client_secret,
                    "redirect_uri": settings.google_redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
            if token_resp.status_code != 200:
                return RedirectResponse(
                    url=f"{settings.frontend_url}/?gmail=error&reason=token_exchange_failed"
                )
            token_data = token_resp.json()

            access_token = token_data.get("access_token", "")
            refresh_token = token_data.get("refresh_token")
            expires_in = int(token_data.get("expires_in", 3600))
            expiry = datetime.now(timezone.utc) + timedelta(seconds=expires_in)

            userinfo_resp = client.get(
                "https://www.googleapis.com/oauth2/v3/userinfo",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            gmail_email = userinfo_resp.json().get("email") if userinfo_resp.status_code == 200 else None
    except httpx.RequestError:
        return RedirectResponse(url=f"{settings.frontend_url}/?gmail=error&reason=network_error")

    access_enc = encrypt_secret(access_token)
    refresh_enc = encrypt_secret(refresh_token) if refresh_token else None

    with get_conn() as conn:
        if refresh_enc:
            conn.execute(
                """
                UPDATE outreach.users
                SET gmail_email = COALESCE(%s, gmail_email),
                    gmail_access_token_enc = %s,
                    gmail_refresh_token_enc = %s,
                    gmail_token_expiry = %s,
                    gmail_connected = TRUE,
                    gmail_needs_reconnect = FALSE
                WHERE id = %s
                """,
                (gmail_email, access_enc, refresh_enc, expiry, user_id),
            )
        else:
            conn.execute(
                """
                UPDATE outreach.users
                SET gmail_email = COALESCE(%s, gmail_email),
                    gmail_access_token_enc = %s,
                    gmail_token_expiry = %s,
                    gmail_connected = TRUE,
                    gmail_needs_reconnect = FALSE
                WHERE id = %s
                """,
                (gmail_email, access_enc, expiry, user_id),
            )

        conn.execute(
            """
            INSERT INTO outreach.sync_state (user_id, last_status, last_error)
            VALUES (%s, 'never', NULL)
            ON CONFLICT (user_id) DO UPDATE SET last_error = NULL
            """,
            (user_id,),
        )
        log_audit_event(
            conn,
            user_id,
            "gmail_connected",
            "user",
            user_id,
            metadata={"gmail_email": gmail_email},
        )

    return RedirectResponse(url=f"{settings.frontend_url}/?gmail=connected")


@router.post("/disconnect")
def gmail_disconnect(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, bool]:
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE outreach.users
            SET gmail_access_token_enc = NULL,
                gmail_refresh_token_enc = NULL,
                gmail_token_expiry = NULL,
                gmail_connected = FALSE,
                gmail_needs_reconnect = FALSE
            WHERE id = %s
            """,
            (current_user["id"],),
        )
        log_audit_event(conn, current_user["id"], "gmail_disconnected", "user", current_user["id"])
    return {"connected": False}
