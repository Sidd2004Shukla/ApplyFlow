from typing import Any, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from auth import get_current_user
from crypto import encrypt_secret, mask_key
from db import get_conn, log_audit_event

router = APIRouter(prefix="/api/settings", tags=["settings"])

ALLOWED_AUTO_ACK_CATEGORIES = frozenset({"out_of_office", "resume_requested"})


class UpdateSettingsRequest(BaseModel):
    full_name: Optional[str] = Field(default=None, max_length=120)
    daily_send_cap: Optional[int] = Field(default=None, ge=1, le=200)
    pacing_delay_seconds: Optional[int] = Field(default=None, ge=10, le=600)
    global_pause: Optional[bool] = None
    dry_run_mode: Optional[bool] = None
    auto_ack_enabled: Optional[bool] = None
    auto_ack_categories: Optional[List[str]] = None


class SaveByokKeyRequest(BaseModel):
    provider: Literal["openrouter", "groq", "gemini"]
    api_key: str = Field(..., min_length=12, max_length=256)


def _fetch_settings(conn: Any, user_id: str) -> dict[str, Any]:
    row = conn.execute(
        """
        SELECT id, email, full_name,
               gmail_connected, gmail_email, gmail_needs_reconnect,
               groq_key_hint, gemini_key_hint,
               daily_send_cap, pacing_delay_seconds,
               global_pause, dry_run_mode,
               auto_ack_enabled, auto_ack_categories
        FROM outreach.users
        WHERE id = %s
        """,
        (user_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return {
        "id": str(row[0]),
        "email": row[1],
        "full_name": row[2],
        "gmail_connected": bool(row[3]),
        "gmail_email": row[4],
        "gmail_needs_reconnect": bool(row[5]),
        "groq_has_key": bool(row[6]),
        "groq_key_hint": row[6],
        "gemini_has_key": bool(row[7]),
        "gemini_key_hint": row[7],
        "daily_send_cap": int(row[8]),
        "pacing_delay_seconds": int(row[9]),
        "global_pause": bool(row[10]),
        "dry_run_mode": bool(row[11]),
        "auto_ack_enabled": bool(row[12]),
        "auto_ack_categories": list(row[13] or []),
    }


@router.get("")
def get_settings_route(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    with get_conn() as conn:
        return _fetch_settings(conn, current_user["id"])


@router.patch("")
def update_settings_route(
    payload: UpdateSettingsRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    updates: List[str] = []
    params: List[Any] = []

    if payload.full_name is not None:
        updates.append("full_name = %s")
        params.append(payload.full_name.strip())
    if payload.daily_send_cap is not None:
        updates.append("daily_send_cap = %s")
        params.append(payload.daily_send_cap)
    if payload.pacing_delay_seconds is not None:
        updates.append("pacing_delay_seconds = %s")
        params.append(payload.pacing_delay_seconds)
    if payload.global_pause is not None:
        updates.append("global_pause = %s")
        params.append(payload.global_pause)
    if payload.dry_run_mode is not None:
        updates.append("dry_run_mode = %s")
        params.append(payload.dry_run_mode)
    if payload.auto_ack_enabled is not None:
        updates.append("auto_ack_enabled = %s")
        params.append(payload.auto_ack_enabled)
    if payload.auto_ack_categories is not None:
        filtered = [c for c in payload.auto_ack_categories if c in ALLOWED_AUTO_ACK_CATEGORIES]
        updates.append("auto_ack_categories = %s")
        params.append(filtered)

    with get_conn() as conn:
        if updates:
            params.append(current_user["id"])
            conn.execute(
                f"UPDATE outreach.users SET {', '.join(updates)} WHERE id = %s",
                tuple(params),
            )
            log_audit_event(
                conn,
                current_user["id"],
                "settings_updated",
                "user",
                current_user["id"],
                metadata={"fields": [u.split(" = ")[0] for u in updates]},
            )
        return _fetch_settings(conn, current_user["id"])


@router.put("/keys")
def save_byok_key(
    payload: SaveByokKeyRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    raw_key = payload.api_key.strip()
    if payload.provider in ("openrouter", "groq") and not raw_key.startswith(("sk-or-", "gsk_")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="OpenRouter API keys should start with 'sk-or-'.",
        )
    if payload.provider == "gemini" and not raw_key.startswith("AIza"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Gemini API keys should start with 'AIza'.",
        )

    encrypted = encrypt_secret(raw_key)
    hint = mask_key(raw_key)

    with get_conn() as conn:
        if payload.provider in ("openrouter", "groq"):
            conn.execute(
                "UPDATE outreach.users SET groq_api_key_enc = %s, groq_key_hint = %s WHERE id = %s",
                (encrypted, hint, current_user["id"]),
            )
        else:
            conn.execute(
                "UPDATE outreach.users SET gemini_api_key_enc = %s, gemini_key_hint = %s WHERE id = %s",
                (encrypted, hint, current_user["id"]),
            )
        log_audit_event(
            conn,
            current_user["id"],
            "byok_key_saved",
            "user",
            current_user["id"],
            metadata={"provider": payload.provider, "hint": hint},
        )
        return _fetch_settings(conn, current_user["id"])


@router.delete("/keys/{provider}")
def delete_byok_key(
    provider: Literal["openrouter", "groq", "gemini"],
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    with get_conn() as conn:
        if provider in ("openrouter", "groq"):
            conn.execute(
                "UPDATE outreach.users SET groq_api_key_enc = NULL, groq_key_hint = NULL WHERE id = %s",
                (current_user["id"],),
            )
        else:
            conn.execute(
                "UPDATE outreach.users SET gemini_api_key_enc = NULL, gemini_key_hint = NULL WHERE id = %s",
                (current_user["id"],),
            )
        log_audit_event(
            conn,
            current_user["id"],
            "byok_key_deleted",
            "user",
            current_user["id"],
            metadata={"provider": provider},
        )
        return _fetch_settings(conn, current_user["id"])
