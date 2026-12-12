"""Authenticated Staff Dashboard and Request Review API endpoints."""

from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.db import get_db
from app.models import (
    AuditLog,
    Feedback,
    FormTemplate,
    GeneratedDocument,
    RequestSession,
    StaffUser,
    ValidationFlag,
)
from app.schemas import StaffReviewUpdateRequest
from app.security import require_staff, require_staff_csrf
from app.services.audit import log_audit

router = APIRouter(prefix="/api/staff", tags=["staff"])


@router.get("/dashboard")
def staff_dashboard(
    db: Session = Depends(get_db),
    user: StaffUser = Depends(require_staff),
):
    total_generated = db.execute(
        select(func.count(RequestSession.id)).where(RequestSession.status.in_(["generated", "purged"]))
    ).scalar_one()
    awaiting_review = db.execute(
        select(func.count(RequestSession.id)).where(
            RequestSession.status.in_(["generated", "purged"]),
            RequestSession.review_status == "pending_review",
        )
    ).scalar_one()
    reviewed_count = db.execute(
        select(func.count(RequestSession.id)).where(RequestSession.review_status == "reviewed")
    ).scalar_one()
    needs_correction = db.execute(
        select(func.count(RequestSession.id)).where(RequestSession.review_status == "needs_correction")
    ).scalar_one()

    recent_logs = db.execute(
        select(AuditLog).order_by(AuditLog.created_at.desc()).limit(12)
    ).scalars().all()

    return {
        "metrics": {
            "total_generated": total_generated,
            "awaiting_review": awaiting_review,
            "reviewed_requests": reviewed_count,
            "needs_correction": needs_correction,
        },
        "recent_activities": [
            {
                "id": log.id,
                "actor_role": log.actor_role,
                "action": log.action,
                "target_type": log.target_type,
                "target_id": log.target_id,
                "details": log.details,
                "created_at": log.created_at,
            }
            for log in recent_logs
        ],
    }


@router.get("/requests")
def list_requests(
    review_status: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: StaffUser = Depends(require_staff),
):
    stmt = (
        select(RequestSession)
        .options(
            joinedload(RequestSession.template).joinedload(FormTemplate.document_type),
            joinedload(RequestSession.generated_document),
            joinedload(RequestSession.reviewer),
            joinedload(RequestSession.validation_flags),
        )
        .order_by(RequestSession.created_at.desc())
        .limit(limit)
    )
    if review_status:
        stmt = stmt.where(RequestSession.review_status == review_status)
    if q:
        stmt = stmt.where(RequestSession.reference_code.ilike(f"%{q.strip()}%"))

    rows = db.execute(stmt).unique().scalars().all()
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
    db: Session = Depends(get_db),
    user: StaffUser = Depends(require_staff),
):
    stmt = (
        select(RequestSession)
        .options(
            joinedload(RequestSession.template).joinedload(FormTemplate.document_type),
            joinedload(RequestSession.generated_document),
            joinedload(RequestSession.reviewer),
            joinedload(RequestSession.validation_flags),
            joinedload(RequestSession.feedback_entries),
        )
        .where(RequestSession.reference_code == reference_code.strip())
    )
    sess = db.execute(stmt).unique().scalar_one_or_none()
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
    db: Session = Depends(get_db),
    user: StaffUser = Depends(require_staff_csrf),
):
    sess = db.execute(
        select(RequestSession).where(RequestSession.reference_code == reference_code.strip())
    ).scalar_one_or_none()
    if not sess:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang request record.")

    sess.review_status = body.review_status
    sess.staff_notes = (body.staff_notes or "").strip() or None
    sess.reviewed_by = user.id
    sess.reviewed_at = datetime.now(timezone.utc)

    if body.rating is not None or (body.staff_notes and body.staff_notes.strip()):
        db.add(
            Feedback(
                session_id=sess.id,
                source_role="staff",
                rating=body.rating,
                comment=(body.staff_notes or "").strip() or None,
                created_by=user.id,
            )
        )

    log_audit(
        db,
        actor_user_id=user.id,
        actor_role=user.role.name,
        action="STAFF_REVIEW_UPDATED",
        target_type="request_session",
        target_id=sess.reference_code,
        details={"review_status": body.review_status},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"ok": True, "review_status": sess.review_status, "reviewed_at": sess.reviewed_at}


@router.get("/requests/{reference_code}/pdf")
def staff_view_pdf(
    reference_code: str,
    request: Request,
    db: Session = Depends(get_db),
    user: StaffUser = Depends(require_staff),
):
    sess = db.execute(
        select(RequestSession)
        .options(joinedload(RequestSession.generated_document))
        .where(RequestSession.reference_code == reference_code.strip())
    ).scalar_one_or_none()
    if not sess or sess.status == "purged" or not sess.generated_document or not sess.generated_document.file_path:
        raise HTTPException(status_code=404, detail="Hindi na available ang PDF (maaaring na-purge na para sa privacy).")

    pdf_path = Path(sess.generated_document.file_path)
    if not pdf_path.is_file():
        raise HTTPException(status_code=404, detail="Hindi mahanap ang PDF file sa storage.")

    log_audit(
        db,
        actor_user_id=user.id,
        actor_role=user.role.name,
        action="STAFF_PDF_VIEWED",
        target_type="request_session",
        target_id=sess.reference_code,
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return FileResponse(
        path=pdf_path,
        media_type="application/pdf",
        filename=sess.generated_document.file_name,
        content_disposition_type="inline",
    )


@router.get("/audit-logs")
def staff_audit_logs(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    user: StaffUser = Depends(require_staff),
):
    logs = db.execute(
        select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit)
    ).scalars().all()
    return {
        "items": [
            {
                "id": log.id,
                "actor_role": log.actor_role,
                "action": log.action,
                "target_type": log.target_type,
                "target_id": log.target_id,
                "details": log.details,
                "created_at": log.created_at,
            }
            for log in logs
        ]
    }
