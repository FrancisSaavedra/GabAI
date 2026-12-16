"""Privacy-safe audit logging helper."""

from typing import Any, Optional
import logging

import psycopg
from psycopg.types.json import Jsonb

logger = logging.getLogger("gabai.audit")


def resolve_details(details: Optional[dict[str, Any]], actor_role: str) -> dict[str, Any]:
    """Return audit details, falling back to a safe non-PII summary when empty.

    Keeps the ``metadata`` column meaningful (role + channel) instead of a bare
    ``{}``, and lets the API normalise legacy rows stored before this metadata
    existed. It never contains resident PII, passwords, or tokens.
    """
    return dict(details) if details else {"role": actor_role, "channel": "portal"}


def log_audit(
    conn: psycopg.Connection,
    *,
    actor_role: str,
    action: str,
    target_type: str,
    target_id: Optional[str] = None,
    actor_user_id: Optional[int] = None,
    details: Optional[dict[str, Any]] = None,
    ip_address: Optional[str] = None,
) -> int:
    """Record one non-PII audit event in the DBA-owned ``gabai.audit_log`` table.

    The DBA table's ``actor_user_id``/``session_id`` columns are foreign keys to
    DBA tables the app does not populate, so they stay NULL and the app
    identifiers (actor role, app actor id, ip) live in the jsonb ``metadata``
    column instead. An empty ``details`` object is never persisted: a safe,
    non-PII summary (role + channel) is used instead so the Admin UI can render
    meaningful context rather than a bare ``{}``.
    """
    safe_details = resolve_details(details, actor_role)
    record = {
        "source": "gabai_application",
        "actor_role": actor_role[:32],
        "app_actor_user_id": actor_user_id,
        "ip_address": ip_address,
        "details": safe_details,
    }
    row = conn.execute(
        """
        INSERT INTO audit_log (action, entity_name, entity_id, occurred_at, metadata)
        VALUES (%s, %s, %s, now(), %s)
        RETURNING audit_id
        """,
        (
            action[:40],
            target_type[:60],
            str(target_id)[:100] if target_id is not None else None,
            Jsonb(record),
        ),
    ).fetchone()
    return row["audit_id"] if row else None
