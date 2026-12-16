"""Authenticated Staff Dashboard and Request Review API endpoints."""

from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse

from app.db import Row, fetch_all, fetch_one, fetch_scalar, get_db
from app.schemas import StaffReviewUpdateRequest
from app.security import require_staff, require_staff_csrf
from app.services.audit import log_audit, resolve_details

router = APIRouter(prefix="/api/staff", tags=["staff"])


def _serialize_audit(row: Row) -> dict:
    meta = row.metadata or {}
    actor_role = meta.get("actor_role") or meta.get("app_actor_role") or ""
    return {
        "id": row.audit_id,
        "actor_role": actor_role,
        "action": row.action,
        "target_type": row.entity_name,
        "target_id": row.entity_id,
        "details": resolve_details(meta.get("details"), actor_role),
        "created_at": row.occurred_at,
    }


def _attach_relations(conn: psycopg.Connection, r: Row) -> Row:
    """Attach template/document_type, generated_document, reviewer, flags, feedback."""
    r.template = fetch_one(conn, "SELECT * FROM form_templates WHERE id = %s", (r.template_id,))
    if r.template:
        r.template.document_type = fetch_one(
            conn, "SELECT * FROM document_types WHERE id = %s", (r.template.document_type_id,)
        )
    r.generated_document = fetch_one(
        conn, "SELECT * FROM generated_documents WHERE session_id = %s", (r.id,)
    )
    r.reviewer = (
        fetch_one(conn, "SELECT id, full_name FROM staff_users WHERE id = %s", (r.reviewed_by,))
        if r.reviewed_by
        else None
    )
    r.validation_flags = fetch_all(
        conn, "SELECT * FROM validation_flags WHERE session_id = %s ORDER BY id", (r.id,)
    )
    r.feedback_entries = fetch_all(
        conn, "SELECT * FROM feedback WHERE session_id = %s ORDER BY id", (r.id,)
    )
    return r


def _load_request_row(conn: psycopg.Connection, reference_code: str) -> Row | None:
    r = fetch_one(
        conn,
        "SELECT * FROM request_sessions WHERE reference_code = %s",
        (reference_code.strip(),),
    )
    return _attach_relations(conn, r) if r else None


@router.get("/dashboard")
def staff_dashboard(
    conn: psycopg.Connection = Depends(get_db),
    user: Row = Depends(require_staff),
):
    total_generated = fetch_scalar(
        conn,
        "SELECT count(*) FROM request_sessions WHERE status IN ('generated', 'purged')",
    )
    awaiting_review = fetch_scalar(
        conn,
        """
        SELECT count(*) FROM request_sessions
        WHERE status IN ('generated', 'purged') AND review_status = 'pending_review'
        """,
    )
    reviewed_count = fetch_scalar(
        conn, "SELECT count(*) FROM request_sessions WHERE review_status = 'reviewed'"
    )
    needs_correction = fetch_scalar(
        conn, "SELECT count(*) FROM request_sessions WHERE review_status = 'needs_correction'"
    )

    recent_logs = fetch_all(
        conn, "SELECT * FROM audit_log ORDER BY occurred_at DESC LIMIT 12"
    )

    return {
        "metrics": {
            "total_generated": total_generated,
            "awaiting_review": awaiting_review,
            "reviewed_requests": reviewed_count,
            "needs_correction": needs_correction,
        },
        "recent_activities": [_serialize_audit(log) for log in recent_logs],
    }


@router.get("/requests")
def list_requests(
    review_status: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    conn: psycopg.Connection = Depends(get_db),
    user: Row = Depends(require_staff),
):
    sql = "SELECT * FROM request_sessions"
    clauses: list[str] = []
    params: list = []
    if review_status:
        clauses.append("review_status = %s")
        params.append(review_status)
    if q:
        clauses.append("reference_code ILIKE %s")
        params.append(f"%{q.strip()}%")
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY created_at DESC LIMIT %s"
    params.append(limit)

    rows = [_attach_relations(conn, r) for r in fetch_all(conn, sql, tuple(params))]
    return {
        "items": [
            {
                "reference_code": r.reference_code,
                "form_code": r.template.document_type.code if r.template and r.template.document_type else "",
                "form_name": r.template.document_type.name_en if r.template and r.template.document_type else r.template.name,
                "status": r.status,
                "review_status": r.review_status,
                "input_mode": r.input_mode,
                "language": r.language,
                "generated_at": r.generated_document.generated_at if r.generated_document else None,
                "created_at": r.created_at,
                "has_pdf": bool(r.generated_document and r.generated_document.file_path and r.status != "purged"),
                "is_purged": r.status == "purged",
                "reviewed_by": r.reviewer.full_name if r.reviewer else None,
                "reviewed_at": r.reviewed_at,
                "unresolved_flags": sum(1 for f in r.validation_flags if not f.resolved),
            }
            for r in rows
        ]
    }


@router.get("/requests/{reference_code}")
def get_request_detail(
    reference_code: str,
    conn: psycopg.Connection = Depends(get_db),
    user: Row = Depends(require_staff),
):
    sess = _load_request_row(conn, reference_code)
    if not sess:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang request record.")

    has_pdf = bool(sess.generated_document and sess.generated_document.file_path and sess.status != "purged")
    return {
        "reference_code": sess.reference_code,
        "form_code": sess.template.document_type.code if sess.template and sess.template.document_type else "",
        "form_name": sess.template.name if sess.template else "",
        "status": sess.status,
        "review_status": sess.review_status,
        "staff_notes": sess.staff_notes,
        "reviewed_by": sess.reviewer.full_name if sess.reviewer else None,
        "reviewed_at": sess.reviewed_at,
        "created_at": sess.created_at,
        "expires_at": sess.expires_at,
        "purged_at": sess.purged_at,
        "is_purged": sess.status == "purged",
        "has_pdf": has_pdf,
        "pdf_url": f"/api/staff/requests/{sess.reference_code}/pdf" if has_pdf else None,
        "validation_flags": [
            {
                "rule_code": f.rule_code,
                "severity": f.severity,
                "message_fil": f.message_fil,
                "message_en": f.message_en,
                "resolved": f.resolved,
                "created_at": f.created_at,
            }
            for f in sess.validation_flags
        ],
        "feedback": [
            {
                "source_role": fb.source_role,
                "rating": fb.rating,
                "ease_label": fb.ease_label,
                "comment": fb.comment,
                "created_at": fb.created_at,
            }
            for fb in sess.feedback_entries
        ],
    }


@router.patch("/requests/{reference_code}/review")
def update_request_review(
    reference_code: str,
    body: StaffReviewUpdateRequest,
    request: Request,
    conn: psycopg.Connection = Depends(get_db),
    user: Row = Depends(require_staff_csrf),
):
    sess = fetch_one(
        conn,
        "SELECT * FROM request_sessions WHERE reference_code = %s",
        (reference_code.strip(),),
    )
    if not sess:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang request record.")

    notes = (body.staff_notes or "").strip() or None
    reviewed_at = datetime.now(timezone.utc)
    conn.execute(
        """
        UPDATE request_sessions
        SET review_status = %s, staff_notes = %s, reviewed_by = %s, reviewed_at = %s, updated_at = now()
        WHERE id = %s
        """,
        (body.review_status, notes, user.id, reviewed_at, sess.id),
    )

    if body.rating is not None or (body.staff_notes and body.staff_notes.strip()):
        conn.execute(
            """
            INSERT INTO feedback (session_id, source_role, rating, comment, created_by, created_at)
            VALUES (%s, 'staff', %s, %s, %s, now())
            """,
            (sess.id, body.rating, notes, user.id),
        )

    log_audit(
        conn,
        actor_user_id=user.id,
        actor_role=user.role.name,
        action="STAFF_REVIEW_UPDATED",
        target_type="request_session",
        target_id=sess.reference_code,
        details={"review_status": body.review_status},
        ip_address=request.client.host if request.client else None,
    )
    conn.commit()
    return {"ok": True, "review_status": body.review_status, "reviewed_at": reviewed_at}


@router.get("/requests/{reference_code}/pdf")
def staff_view_pdf(
    reference_code: str,
    request: Request,
    conn: psycopg.Connection = Depends(get_db),
    user: Row = Depends(require_staff),
):
    sess = fetch_one(
        conn,
        """
        SELECT id, reference_code, status, input_mode, language
        FROM request_sessions WHERE reference_code = %s
        """,
        (reference_code.strip(),),
    )
    gen_doc = (
        fetch_one(conn, "SELECT * FROM generated_documents WHERE session_id = %s", (sess.id,))
        if sess
        else None
    )
    if not sess or sess.status == "purged" or not gen_doc or not gen_doc.file_path:
        raise HTTPException(status_code=404, detail="Hindi na available ang PDF (maaaring na-purge na para sa privacy).")

    pdf_path = Path(gen_doc.file_path)
    if not pdf_path.is_file():
        raise HTTPException(status_code=404, detail="Hindi mahanap ang PDF file sa storage.")

    log_audit(
        conn,
        actor_user_id=user.id,
        actor_role=user.role.name,
        action="STAFF_PDF_VIEWED",
        target_type="request_session",
        target_id=sess.reference_code,
        details={
            "input_mode": sess.input_mode,
            "language": sess.language,
            "session_status": sess.status,
        },
        ip_address=request.client.host if request.client else None,
    )
    conn.commit()
    return FileResponse(
        path=pdf_path,
        media_type="application/pdf",
        filename=gen_doc.file_name,
        content_disposition_type="inline",
    )


@router.get("/audit-logs")
def staff_audit_logs(
    limit: int = Query(default=50, ge=1, le=200),
    conn: psycopg.Connection = Depends(get_db),
    user: Row = Depends(require_staff),
):
    logs = fetch_all(conn, "SELECT * FROM audit_log ORDER BY occurred_at DESC LIMIT %s", (limit,))
    return {"items": [_serialize_audit(log) for log in logs]}
