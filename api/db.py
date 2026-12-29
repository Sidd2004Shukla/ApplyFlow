from contextlib import contextmanager
from typing import Iterator

import psycopg

from config import get_settings


@contextmanager
def get_conn() -> Iterator[psycopg.Connection]:
    """
    Connect to Neon Postgres via PgBouncer Transaction Pooler.
    Always sets `prepare_threshold=None` to prevent prepared statement collisions.
    """
    settings = get_settings()
    if not settings.database_url:
        raise RuntimeError("Missing DATABASE_URL environment variable")
    conn = psycopg.connect(settings.database_url, prepare_threshold=None, connect_timeout=10)
    try:
        with conn.transaction():
            yield conn
    finally:
        conn.close()


def log_audit_event(
    conn: psycopg.Connection,
    user_id: str,
    event_type: str,
    entity_type: str | None = None,
    entity_id: str | None = None,
    model_used: str | None = None,
    metadata: dict | None = None,
) -> None:
    import json

    conn.execute(
        """
        INSERT INTO outreach.audit_events
            (user_id, event_type, entity_type, entity_id, model_used, metadata)
        VALUES (%s, %s, %s, %s, %s, %s::jsonb)
        """,
        (
            user_id,
            event_type,
            entity_type,
            entity_id,
            model_used,
            json.dumps(metadata or {}),
        ),
    )
