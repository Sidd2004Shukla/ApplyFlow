import csv
import io
import re
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from openpyxl import load_workbook
from pydantic import BaseModel, Field

from auth import get_current_user
from db import get_conn, log_audit_event

router = APIRouter(prefix="/api/contacts", tags=["contacts"])

_EMAIL_RE = re.compile(r"^[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}$")


class ContactInput(BaseModel):
    email: str
    name: Optional[str] = None
    company: Optional[str] = None
    role: Optional[str] = None
    source: Optional[str] = None
    custom_hook: Optional[str] = None
    notes: Optional[str] = None


class BulkSaveContactsRequest(BaseModel):
    contacts: List[ContactInput] = Field(..., min_length=1, max_length=500)


class UpdateContactRequest(BaseModel):
    name: Optional[str] = None
    company: Optional[str] = None
    role: Optional[str] = None
    custom_hook: Optional[str] = None
    notes: Optional[str] = None
    selected_resume_tag: Optional[str] = None
    opted_out: Optional[bool] = None


def _norm_email(val: Any) -> str:
    return str(val or "").strip().lower()


def _clean_opt(val: Any) -> Optional[str]:
    s = str(val or "").strip()
    return s if s else None


def _rows_to_contacts(headers: List[str], raw_rows: List[List[Any]]) -> List[dict[str, Optional[str]]]:
    norm_headers = [re.sub(r"[^a-z0-9]+", "_", str(h or "").strip().lower()).strip("_") for h in headers]

    def pick(row: List[Any], aliases: tuple[str, ...]) -> Optional[str]:
        for alias in aliases:
            if alias in norm_headers:
                idx = norm_headers.index(alias)
                if idx < len(row):
                    return _clean_opt(row[idx])
        return None

    parsed = []
    for row in raw_rows:
        if not any(cell is not None and str(cell).strip() for cell in row):
            continue
        email = _norm_email(pick(row, ("email", "e_mail", "email_address", "mail")))
        parsed.append(
            {
                "email": email,
                "name": pick(row, ("name", "full_name", "recruiter_name", "contact_name")),
                "company": pick(row, ("company", "company_name", "organization", "org")),
                "role": pick(row, ("role", "job_title", "title", "position")),
                "source": pick(row, ("source", "origin", "platform")),
                "custom_hook": pick(row, ("custom_hook", "hook", "personalization")),
                "notes": pick(row, ("notes", "note", "job_description", "jd", "description")),
            }
        )
    return parsed


@router.get("")
def list_contacts(
    search: Optional[str] = Query(default=None),
    contact_status: Optional[str] = Query(default=None, alias="status"),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    clauses = ["user_id = %s"]
    params: List[Any] = [current_user["id"]]

    if contact_status:
        clauses.append("status = %s")
        params.append(contact_status)
    if search:
        like = f"%{search.strip().lower()}%"
        clauses.append(
            "(LOWER(email) LIKE %s OR LOWER(COALESCE(name,'')) LIKE %s OR LOWER(COALESCE(company,'')) LIKE %s OR LOWER(COALESCE(role,'')) LIKE %s)"
        )
        params.extend([like, like, like, like])

    sql = f"""
        SELECT id, email, name, company, role, source, custom_hook, notes,
               selected_resume_tag, selected_resume_id, status, opted_out,
               last_contacted_at, next_follow_up_at, created_at
        FROM outreach.contacts
        WHERE {' AND '.join(clauses)}
        ORDER BY created_at DESC
        LIMIT 500
    """
    with get_conn() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()

    return {
        "items": [
            {
                "id": str(r[0]),
                "email": r[1],
                "name": r[2],
                "company": r[3],
                "role": r[4],
                "source": r[5],
                "custom_hook": r[6],
                "notes": r[7],
                "selected_resume_tag": r[8],
                "selected_resume_id": str(r[9]) if r[9] else None,
                "status": r[10],
                "opted_out": bool(r[11]),
                "last_contacted_at": r[12].isoformat() if r[12] else None,
                "next_follow_up_at": r[13].isoformat() if r[13] else None,
                "created_at": r[14].isoformat() if r[14] else None,
            }
            for r in rows
        ]
    }


@router.post("/parse")
async def parse_contacts(
    pasted_text: Optional[str] = Form(default=None),
    file: Optional[UploadFile] = File(default=None),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Validate CSV/XLSX/pasted contacts and return a preview before saving."""
    candidates: List[dict[str, Optional[str]]] = []

    if file is not None:
        raw_bytes = await file.read()
        fname = (file.filename or "").lower()
        if fname.endswith(".xlsx"):
            wb = load_workbook(io.BytesIO(raw_bytes), read_only=True, data_only=True)
            ws = wb.active
            all_rows = [list(r) for r in ws.iter_rows(values_only=True)]
            if len(all_rows) >= 2:
                candidates = _rows_to_contacts([str(h or "") for h in all_rows[0]], all_rows[1:])
        else:
            text = raw_bytes.decode("utf-8-sig", errors="replace")
            reader = list(csv.reader(io.StringIO(text)))
            if len(reader) >= 2:
                candidates = _rows_to_contacts(reader[0], reader[1:])
    elif pasted_text:
        lines = [ln.strip() for ln in pasted_text.splitlines() if ln.strip()]
        if not lines:
            return {"items": [], "counts": {"valid": 0, "duplicate": 0, "invalid": 0}}
        first_lower = lines[0].lower()
        if "email" in first_lower and ("," in first_lower or "\t" in first_lower):
            delim = "\t" if "\t" in lines[0] else ","
            reader = list(csv.reader(io.StringIO(pasted_text), delimiter=delim))
            candidates = _rows_to_contacts(reader[0], reader[1:])
        else:
            for ln in lines:
                parts = [p.strip() for p in re.split(r"[,;\t]", ln)]
                candidates.append(
                    {
                        "email": _norm_email(parts[0] if len(parts) > 0 else ""),
                        "name": _clean_opt(parts[1] if len(parts) > 1 else None),
                        "company": _clean_opt(parts[2] if len(parts) > 2 else None),
                        "role": _clean_opt(parts[3] if len(parts) > 3 else None),
                        "source": "paste",
                        "custom_hook": None,
                        "notes": _clean_opt(parts[4] if len(parts) > 4 else None),
                    }
                )
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide either a CSV/XLSX file or pasted contact text.",
        )

    with get_conn() as conn:
        existing_rows = conn.execute(
            "SELECT email FROM outreach.contacts WHERE user_id = %s",
            (current_user["id"],),
        ).fetchall()
    existing_emails = {r[0].lower() for r in existing_rows}

    seen_in_batch = set()
    preview = []
    counts = {"valid": 0, "duplicate": 0, "invalid": 0}

    for item in candidates:
        email = _norm_email(item.get("email"))
        if not email or not _EMAIL_RE.match(email):
            validation = "invalid"
        elif email in existing_emails or email in seen_in_batch:
            validation = "duplicate"
        else:
            validation = "valid"
            seen_in_batch.add(email)

        counts[validation] += 1
        preview.append({**item, "email": email, "validation": validation})

    return {"items": preview, "counts": counts}


@router.post("/bulk", status_code=status.HTTP_201_CREATED)
def bulk_save_contacts(
    payload: BulkSaveContactsRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, int]:
    rows_to_insert = []
    skipped = 0

    for c in payload.contacts:
        email = _norm_email(c.email)
        if not _EMAIL_RE.match(email):
            skipped += 1
            continue
        rows_to_insert.append(
            (
                current_user["id"],
                email,
                _clean_opt(c.name),
                _clean_opt(c.company),
                _clean_opt(c.role),
                _clean_opt(c.source),
                _clean_opt(c.custom_hook),
                _clean_opt(c.notes),
            )
        )

    saved = 0
    with get_conn() as conn:
        if rows_to_insert:
            before_count = conn.execute(
                "SELECT COUNT(*) FROM outreach.contacts WHERE user_id = %s",
                (current_user["id"],),
            ).fetchone()[0]

            with conn.cursor() as cur:
                cur.executemany(
                    """
                    INSERT INTO outreach.contacts
                        (user_id, email, name, company, role, source, custom_hook, notes)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (user_id, email) DO NOTHING
                    """,
                    rows_to_insert,
                )

            after_count = conn.execute(
                "SELECT COUNT(*) FROM outreach.contacts WHERE user_id = %s",
                (current_user["id"],),
            ).fetchone()[0]
            saved = int(after_count) - int(before_count)
            skipped += len(rows_to_insert) - saved

        log_audit_event(
            conn,
            current_user["id"],
            "contacts_imported",
            "contact",
            metadata={"saved": saved, "skipped": skipped},
        )

    return {"saved": saved, "skipped": skipped}


@router.patch("/{contact_id}")
def update_contact(
    contact_id: str,
    payload: UpdateContactRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT id FROM outreach.contacts WHERE id = %s AND user_id = %s",
            (contact_id, current_user["id"]),
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contact not found")

        updates = []
        params: List[Any] = []
        for field in ("name", "company", "role", "custom_hook", "notes", "selected_resume_tag"):
            val = getattr(payload, field)
            if val is not None:
                updates.append(f"{field} = %s")
                params.append(_clean_opt(val))
        if payload.opted_out is not None:
            updates.append("opted_out = %s")
            params.append(payload.opted_out)
            if payload.opted_out:
                updates.append("opted_out_at = NOW()")
                updates.append("status = 'opted_out'")

        if updates:
            params.extend([contact_id, current_user["id"]])
            conn.execute(
                f"UPDATE outreach.contacts SET {', '.join(updates)} WHERE id = %s AND user_id = %s",
                tuple(params),
            )
        return {"updated": True}


@router.delete("/{contact_id}")
def delete_contact(
    contact_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, bool]:
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM outreach.contacts WHERE id = %s AND user_id = %s",
            (contact_id, current_user["id"]),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contact not found")
    return {"deleted": True}
