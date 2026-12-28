import re
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from pydantic import BaseModel, Field

from auth import get_current_user
from db import get_conn, log_audit_event

router = APIRouter(prefix="/api/resumes", tags=["resumes"])

MAX_PDF_BYTES = 5 * 1024 * 1024  # 5 MB
_TAG_RE = re.compile(r"^[a-z0-9][a-z0-9_/-]{0,31}$")


class UpdateResumeRequest(BaseModel):
    label: Optional[str] = Field(default=None, min_length=1, max_length=120)
    category_tag: Optional[str] = Field(default=None, min_length=1, max_length=32)
    short_skill_summary: Optional[str] = Field(default=None, min_length=3, max_length=1200)
    is_default: Optional[bool] = None


def _normalize_tag(tag: str) -> str:
    cleaned = tag.strip().lower().replace(" ", "_")
    if not _TAG_RE.match(cleaned):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="category_tag must be alphanumeric lowercase (e.g. ai, react, backend, general)",
        )
    return cleaned


@router.get("")
def list_resumes(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    """Return resume metadata ONLY (never returns PDF bytes on list)."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, label, category_tag, short_skill_summary, original_filename,
                   file_size_bytes, version, is_default, created_at, updated_at
            FROM outreach.resumes
            WHERE user_id = %s
            ORDER BY is_default DESC, category_tag ASC, version DESC
            """,
            (current_user["id"],),
        ).fetchall()

    return {
        "items": [
            {
                "id": str(r[0]),
                "label": r[1],
                "category_tag": r[2],
                "short_skill_summary": r[3],
                "original_filename": r[4],
                "file_size_bytes": int(r[5]),
                "version": int(r[6]),
                "is_default": bool(r[7]),
                "created_at": r[8].isoformat() if r[8] else None,
                "updated_at": r[9].isoformat() if r[9] else None,
            }
            for r in rows
        ]
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload_resume(
    label: str = Form(..., min_length=1, max_length=120),
    category_tag: str = Form(..., min_length=1, max_length=32),
    short_skill_summary: str = Form(..., min_length=3, max_length=1200),
    is_default: bool = Form(False),
    file: UploadFile = File(...),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    normalized_tag = _normalize_tag(category_tag)

    filename = (file.filename or "resume.pdf").strip()
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only PDF files (.pdf) are accepted.",
        )

    if file.content_type and file.content_type not in ("application/pdf", "application/octet-stream"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid file MIME type. Upload a valid PDF.",
        )

    content = await file.read()
    if len(content) == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty.")
    if len(content) > MAX_PDF_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="PDF file exceeds the 5 MB limit.",
        )
    # Validate real PDF magic header
    if not content.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File content is not a valid PDF document.",
        )

    with get_conn() as conn:
        next_ver = conn.execute(
            """
            SELECT COALESCE(MAX(version), 0) + 1
            FROM outreach.resumes
            WHERE user_id = %s AND category_tag = %s
            """,
            (current_user["id"], normalized_tag),
        ).fetchone()[0]

        if is_default:
            conn.execute(
                "UPDATE outreach.resumes SET is_default = FALSE WHERE user_id = %s",
                (current_user["id"],),
            )

        row = conn.execute(
            """
            INSERT INTO outreach.resumes
                (user_id, label, category_tag, short_skill_summary, original_filename,
                 file_size_bytes, mime_type, version, is_default)
            VALUES (%s, %s, %s, %s, %s, %s, 'application/pdf', %s, %s)
            RETURNING id, label, category_tag, short_skill_summary, original_filename,
                      file_size_bytes, version, is_default, created_at, updated_at
            """,
            (
                current_user["id"],
                label.strip(),
                normalized_tag,
                short_skill_summary.strip(),
                filename[:200],
                len(content),
                int(next_ver),
                bool(is_default),
            ),
        ).fetchone()
        resume_id = str(row[0])

        conn.execute(
            """
            INSERT INTO outreach.resume_files (resume_id, user_id, content)
            VALUES (%s, %s, %s)
            """,
            (resume_id, current_user["id"], content),
        )
        log_audit_event(
            conn,
            current_user["id"],
            "resume_uploaded",
            "resume",
            resume_id,
            metadata={"category_tag": normalized_tag, "version": int(next_ver), "size": len(content)},
        )

    return {
        "id": resume_id,
        "label": row[1],
        "category_tag": row[2],
        "short_skill_summary": row[3],
        "original_filename": row[4],
        "file_size_bytes": int(row[5]),
        "version": int(row[6]),
        "is_default": bool(row[7]),
        "created_at": row[8].isoformat() if row[8] else None,
        "updated_at": row[9].isoformat() if row[9] else None,
    }


@router.patch("/{resume_id}")
def update_resume(
    resume_id: str,
    payload: UpdateResumeRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT id FROM outreach.resumes WHERE id = %s AND user_id = %s",
            (resume_id, current_user["id"]),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found")

        updates = []
        params: list[Any] = []
        if payload.label is not None:
            updates.append("label = %s")
            params.append(payload.label.strip())
        if payload.category_tag is not None:
            updates.append("category_tag = %s")
            params.append(_normalize_tag(payload.category_tag))
        if payload.short_skill_summary is not None:
            updates.append("short_skill_summary = %s")
            params.append(payload.short_skill_summary.strip())
        if payload.is_default is not None:
            if payload.is_default:
                conn.execute(
                    "UPDATE outreach.resumes SET is_default = FALSE WHERE user_id = %s",
                    (current_user["id"],),
                )
            updates.append("is_default = %s")
            params.append(payload.is_default)

        if updates:
            params.extend([resume_id, current_user["id"]])
            conn.execute(
                f"UPDATE outreach.resumes SET {', '.join(updates)} WHERE id = %s AND user_id = %s",
                tuple(params),
            )

        row = conn.execute(
            """
            SELECT id, label, category_tag, short_skill_summary, original_filename,
                   file_size_bytes, version, is_default, created_at, updated_at
            FROM outreach.resumes
            WHERE id = %s AND user_id = %s
            """,
            (resume_id, current_user["id"]),
        ).fetchone()

    return {
        "id": str(row[0]),
        "label": row[1],
        "category_tag": row[2],
        "short_skill_summary": row[3],
        "original_filename": row[4],
        "file_size_bytes": int(row[5]),
        "version": int(row[6]),
        "is_default": bool(row[7]),
        "created_at": row[8].isoformat() if row[8] else None,
        "updated_at": row[9].isoformat() if row[9] else None,
    }


@router.get("/{resume_id}/download")
def download_resume(
    resume_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> Response:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT r.original_filename, f.content
            FROM outreach.resumes r
            JOIN outreach.resume_files f ON f.resume_id = r.id
            WHERE r.id = %s AND r.user_id = %s AND f.user_id = %s
            """,
            (resume_id, current_user["id"], current_user["id"]),
        ).fetchone()

    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found")

    safe_name = re.sub(r'[^A-Za-z0-9._-]', "_", row[0])
    return Response(
        content=bytes(row[1]),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


@router.delete("/{resume_id}")
def delete_resume(
    resume_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, bool]:
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM outreach.resumes WHERE id = %s AND user_id = %s",
            (resume_id, current_user["id"]),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found")
        log_audit_event(conn, current_user["id"], "resume_deleted", "resume", resume_id)
    return {"deleted": True}
