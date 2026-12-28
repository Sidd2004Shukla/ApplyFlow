from datetime import datetime, timedelta, timezone
from typing import Any, Optional
import re

import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from passlib.context import CryptContext
from pydantic import BaseModel, Field, field_validator

from config import get_settings
from db import get_conn, log_audit_event

router = APIRouter(prefix="/api/auth", tags=["auth"])
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
bearer_scheme = HTTPBearer(auto_error=False)
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=8, max_length=128)
    full_name: Optional[str] = Field(default=None, max_length=120)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if not _EMAIL_RE.match(cleaned):
            raise ValueError("Invalid email address")
        return cleaned


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        return v.strip().lower()


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


def create_access_token(user_id: str, email: str, purpose: str = "session", ttl_minutes: int | None = None) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=ttl_minutes or settings.jwt_expire_minutes)
    payload = {
        "sub": user_id,
        "email": email,
        "purpose": purpose,
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_token(token: str, expected_purpose: str = "session") -> dict[str, Any]:
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token expired") from exc
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token") from exc
    if payload.get("purpose", "session") != expected_purpose:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token purpose")
    return payload


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> dict[str, Any]:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token")
    payload = decode_token(credentials.credentials, expected_purpose="session")
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token payload")

    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT id, email, full_name, gmail_connected, gmail_email, gmail_needs_reconnect, created_at
            FROM outreach.users
            WHERE id = %s
            """,
            (user_id,),
        ).fetchone()

    if not row:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    return {
        "id": str(row[0]),
        "email": row[1],
        "full_name": row[2],
        "gmail_connected": bool(row[3]),
        "gmail_email": row[4],
        "gmail_needs_reconnect": bool(row[5]),
        "created_at": row[6].isoformat() if row[6] else None,
    }


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest) -> dict[str, Any]:
    pw_hash = hash_password(payload.password)
    with get_conn() as conn:
        exists = conn.execute(
            "SELECT 1 FROM outreach.users WHERE email = %s",
            (payload.email,),
        ).fetchone()
        if exists:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists",
            )
        row = conn.execute(
            """
            INSERT INTO outreach.users (email, password_hash, full_name)
            VALUES (%s, %s, %s)
            RETURNING id, email, full_name, gmail_connected, gmail_email, gmail_needs_reconnect, created_at
            """,
            (payload.email, pw_hash, payload.full_name),
        ).fetchone()
        user_id = str(row[0])
        conn.execute(
            "INSERT INTO outreach.sync_state (user_id) VALUES (%s) ON CONFLICT DO NOTHING",
            (user_id,),
        )
        log_audit_event(conn, user_id, "user_registered", "user", user_id)

    token = create_access_token(user_id, row[1])
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user_id,
            "email": row[1],
            "full_name": row[2],
            "gmail_connected": bool(row[3]),
            "gmail_email": row[4],
            "gmail_needs_reconnect": bool(row[5]),
            "created_at": row[6].isoformat() if row[6] else None,
        },
    }


@router.post("/login")
def login(payload: LoginRequest) -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT id, email, password_hash, full_name, gmail_connected, gmail_email,
                   gmail_needs_reconnect, created_at
            FROM outreach.users
            WHERE email = %s
            """,
            (payload.email,),
        ).fetchone()

    if not row or not verify_password(payload.password, row[2]):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    user_id = str(row[0])
    token = create_access_token(user_id, row[1])
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user_id,
            "email": row[1],
            "full_name": row[3],
            "gmail_connected": bool(row[4]),
            "gmail_email": row[5],
            "gmail_needs_reconnect": bool(row[6]),
            "created_at": row[7].isoformat() if row[7] else None,
        },
    }


@router.get("/me")
def me(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return current_user
