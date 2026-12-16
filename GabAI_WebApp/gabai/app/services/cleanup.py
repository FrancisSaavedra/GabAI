"""Privacy retention cleanup service.

Purges expired resident personal form answers, raw speech transcripts, and
generated PDF files while preserving anonymous session metadata and audit logs.
"""

from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import psycopg

from app.db import Row, fetch_all, fetch_one
from app.services.audit import log_audit


def purge_session_personal_data(
    conn: psycopg.Connection,
    session: Row,
    *,
    actor_role: str = "system",
    actor_user_id: Optional[int] = None,
    reason: str = "retention_cleanup",
) -> bool:
    """Purge PII answers and generated PDF file for one session."""
    if session.status == "purged":
        return False

    now = datetime.now(timezone.utc)

    conn.execute("DELETE FROM form_answers WHERE session_id = %s", (session.id,))
    conn.execute(
        "UPDATE conversation_turns SET raw_transcript = NULL WHERE session_id = %s",
        (session.id,),
    )

    gen_doc = fetch_one(
        conn, "SELECT id, file_path FROM generated_documents WHERE session_id = %s", (session.id,)
    )
    if gen_doc:
        if gen_doc.file_path:
            try:
                p = Path(gen_doc.file_path)
                if p.is_file():
                    p.unlink()
            except OSError:
                pass
        conn.execute(
            "UPDATE generated_documents SET file_path = NULL, purged_at = %s WHERE id = %s",
            (now, gen_doc.id),
        )

    conn.execute(
        "UPDATE request_sessions SET status = 'purged', purged_at = %s, updated_at = now() WHERE id = %s",
        (now, session.id),
    )
    session.status = "purged"
    session.purged_at = now

    log_audit(
        conn,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="SESSION_PII_PURGED",
        target_type="request_session",
        target_id=session.reference_code,
        details={"reason": reason},
    )
    return True


def run_expired_session_cleanup(
    conn: psycopg.Connection,
    *,
    actor_role: str = "system",
    actor_user_id: Optional[int] = None,
) -> int:
    """Purge all sessions whose retention window has expired."""
    now = datetime.now(timezone.utc)
    expired = fetch_all(
        conn,
        "SELECT * FROM request_sessions WHERE status <> 'purged' AND expires_at <= %s",
        (now,),
    )

    purged_count = 0
    for sess in expired:
        if purge_session_personal_data(
            conn,
            sess,
            actor_role=actor_role,
            actor_user_id=actor_user_id,
            reason="expired_retention_window",
        ):
            purged_count += 1

    if purged_count:
        conn.commit()
    return purged_count
