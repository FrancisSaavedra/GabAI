"""Privacy retention cleanup service.

Purges expired resident personal form answers, raw speech transcripts, and
generated PDF files while preserving anonymous session metadata and audit logs.
"""

from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.models import ConversationTurn, FormAnswer, GeneratedDocument, RequestSession
from app.services.audit import log_audit


def purge_session_personal_data(
    db: Session,
    session: RequestSession,
    *,
    actor_role: str = "system",
    actor_user_id: Optional[int] = None,
    reason: str = "retention_cleanup",
) -> bool:
    """Purge PII answers and generated PDF file for one session."""
    if session.status == "purged":
        return False

    now = datetime.now(timezone.utc)

    # 1. Delete resident personal answers
    db.execute(delete(FormAnswer).where(FormAnswer.session_id == session.id))

    # 2. Clear any raw speech transcripts in conversation turns
    db.execute(
        update(ConversationTurn)
        .where(ConversationTurn.session_id == session.id)
        .values(raw_transcript=None)
    )

    # 3. Delete generated PDF file from storage if present
    gen_doc = db.execute(
        select(GeneratedDocument).where(GeneratedDocument.session_id == session.id)
    ).scalar_one_or_none()
    if gen_doc:
        if gen_doc.file_path:
            try:
                p = Path(gen_doc.file_path)
                if p.is_file():
                    p.unlink()
            except OSError:
                pass
        gen_doc.file_path = None
        gen_doc.purged_at = now

    session.status = "purged"
    session.purged_at = now

    log_audit(
        db,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action="SESSION_PII_PURGED",
        target_type="request_session",
        target_id=session.reference_code,
        details={"reason": reason},
    )
    return True


def run_expired_session_cleanup(
    db: Session,
    *,
    actor_role: str = "system",
    actor_user_id: Optional[int] = None,
) -> int:
    """Purge all sessions whose retention window has expired."""
    now = datetime.now(timezone.utc)
    expired = db.execute(
        select(RequestSession).where(
            RequestSession.status != "purged",
            RequestSession.expires_at <= now,
        )
    ).scalars().all()

    purged_count = 0
    for sess in expired:
        if purge_session_personal_data(
            db,
            sess,
            actor_role=actor_role,
            actor_user_id=actor_user_id,
            reason="expired_retention_window",
        ):
            purged_count += 1

    if purged_count:
        db.commit()
    return purged_count
