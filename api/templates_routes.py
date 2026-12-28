from typing import Any, Dict, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from auth import get_current_user
from db import get_conn, log_audit_event

router = APIRouter(prefix="/api/templates", tags=["templates"])

TemplateType = Literal["initial_outreach", "follow_up", "reply_ack"]

DEFAULT_TEMPLATES: Dict[str, Dict[str, str]] = {
    "initial_outreach": {
        "name": "Initial Outreach",
        "subject": "Application for Software Engineering Opportunities",
        "body": (
            "Hi there,\n\n"
            "I hope you're doing well. I'm reaching out to express my interest in "
            "any relevant software engineering opportunities on your team.\n\n"
            "I've attached my resume for your review. If my background aligns with "
            "any current or upcoming openings, I'd love to connect and share more details.\n\n"
            "Thank you for your time!\n\n"
            "Best regards,"
        ),
    },
    "follow_up": {
        "name": "Follow-Up",
        "subject": "Following up: Software Engineering Opportunities",
        "body": (
            "Hi there,\n\n"
            "Just floating my previous note back to the top of your inbox regarding "
            "any relevant software engineering openings on your team.\n\n"
            "No rush at all—I'm happy to share anything else that would be helpful. "
            "Thanks again for your time!\n\n"
            "Best regards,"
        ),
    },
    "reply_ack": {
        "name": "Reply Acknowledgement",
        "subject": "Re: Software Engineering Opportunities",
        "body": (
            "Hi there,\n\n"
            "Thank you so much for getting back to me! I really appreciate your response "
            "and look forward to staying in touch.\n\n"
            "Best regards,"
        ),
    },
}


class SaveTemplateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    subject: str = Field(default="", max_length=250)
    body: str = Field(..., min_length=1, max_length=10000)


@router.get("")
def list_templates(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, template_type, name, subject, body, updated_at
            FROM outreach.templates
            WHERE user_id = %s
            ORDER BY template_type ASC
            """,
            (current_user["id"],),
        ).fetchall()

    saved_map = {
        r[1]: {
            "id": str(r[0]),
            "template_type": r[1],
            "name": r[2],
            "subject": r[3],
            "body": r[4],
            "is_saved": True,
            "updated_at": r[5].isoformat() if r[5] else None,
        }
        for r in rows
    }

    items = []
    for t_type in ("initial_outreach", "follow_up", "reply_ack"):
        if t_type in saved_map:
            items.append(saved_map[t_type])
        else:
            defaults = DEFAULT_TEMPLATES[t_type]
            items.append(
                {
                    "id": None,
                    "template_type": t_type,
                    "name": defaults["name"],
                    "subject": defaults["subject"],
                    "body": defaults["body"],
                    "is_saved": False,
                    "updated_at": None,
                }
            )
    return {"items": items}


@router.put("/{template_type}")
def upsert_template(
    template_type: TemplateType,
    payload: SaveTemplateRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute(
            """
            INSERT INTO outreach.templates (user_id, template_type, name, subject, body)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (user_id, template_type)
            DO UPDATE SET
                name = EXCLUDED.name,
                subject = EXCLUDED.subject,
                body = EXCLUDED.body,
                updated_at = NOW()
            RETURNING id, template_type, name, subject, body, updated_at
            """,
            (
                current_user["id"],
                template_type,
                payload.name.strip(),
                payload.subject.strip(),
                payload.body.strip(),
            ),
        ).fetchone()
        log_audit_event(
            conn,
            current_user["id"],
            "template_saved",
            "template",
            str(row[0]),
            metadata={"template_type": template_type},
        )

    return {
        "id": str(row[0]),
        "template_type": row[1],
        "name": row[2],
        "subject": row[3],
        "body": row[4],
        "is_saved": True,
        "updated_at": row[5].isoformat() if row[5] else None,
    }
