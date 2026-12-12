"""Privacy-safe audit logging helper with a DBA audit bridge."""

from typing import Any, Optional
import json
import logging

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models import AuditLog

logger = logging.getLogger("gabai.audit")


def log_audit(
    db: Session,
    *,
    actor_role: str,
    action: str,
    target_type: str,
    target_id: Optional[str] = None,
    actor_user_id: Optional[int] = None,
    details: Optional[dict[str, Any]] = None,
    ip_address: Optional[str] = None,
) -> AuditLog:
    """Record the app audit event and mirror a minimal event into gabai.audit_log.

    The app's own audit_logs row remains authoritative for app-specific details.
    DBA actor/session foreign keys are deliberately NULL because app IDs are not
    DBA IDs. App identifiers are recorded as metadata instead.
    """
    safe_details = details or {}
    entry = AuditLog(
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action=action,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        details=safe_details,
        ip_address=ip_address,
    )
    db.add(entry)

    # Mirror only non-PII identifiers/context. Do not copy resident answers,
    # conversation transcripts, comments, or arbitrary details into the DBA log.
    metadata = {
        "source": "gabai_application",
        "app_actor_user_id": actor_user_id,
        "app_actor_role": actor_role[:32],
        "app_target_id": str(target_id) if target_id is not None else None,
    }
    try:
        # A savepoint prevents a bridge failure from breaking the resident/staff
        # workflow or the app's own audit_logs insert.
        with db.begin_nested():
            db.execute(
                text(
                    """
                    INSERT INTO gabai.audit_log
                        (actor_user_id, session_id, action, entity_name, entity_id, metadata)
                    VALUES
                        (NULL, NULL, :action, :entity_name, NULL, CAST(:metadata AS jsonb))
                    """
                ),
                {
                    "action": action[:40],
                    "entity_name": target_type[:60],
                    "metadata": json.dumps(metadata),
                },
            )
    except SQLAlchemyError:
        # Keep the primary app workflow operational if DBA mirroring is
        # temporarily unavailable. The failure is visible in the server log.
        logger.exception("Could not mirror GabAI application event into gabai.audit_log")

    return entry
