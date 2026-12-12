"""Administrator Dashboard API endpoints (RBAC: admin only)."""

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.config import Settings, get_settings
from app.db import get_db
from app.models import (
    AuditLog,
    DocumentRequirement,
    DocumentType,
    Feedback,
    FormField,
    FormTemplate,
    RequestSession,
    Role,
    StaffUser,
    SystemLabel,
    ValidationFlag,
)
from app.schemas import (
    CreateStaffUserRequest,
    FormFieldPayload,
    RequirementPayload,
    SystemLabelUpdateRequest,
    TemplatePayload,
    UpdateStaffUserRequest,
)
from app.security import hash_password, require_admin, require_admin_csrf
from app.services.audit import log_audit
from app.services.cleanup import purge_session_personal_data, run_expired_session_cleanup

router = APIRouter(prefix="/api/admin", tags=["admin"])

MAX_TEMPLATE_PDF_BYTES = 10 * 1024 * 1024  # 10 MB


# --- Staff Account Management ---
@router.get("/users")
def list_users(
    db: Session = Depends(get_db),
    admin: StaffUser = Depends(require_admin),
):
    users = db.execute(
        select(StaffUser).options(joinedload(StaffUser.role)).order_by(StaffUser.id)
    ).scalars().all()
    return {
        "items": [
            {
                "id": u.id,
                "username": u.username,
                "full_name": u.full_name,
                "email": u.email,
                "role": u.role.name,
                "is_active": u.is_active,
                "last_login_at": u.last_login_at,
                "created_at": u.created_at,
            }
            for u in users
        ]
    }


@router.post("/users", status_code=status.HTTP_201_CREATED)
def create_user(
    body: CreateStaffUserRequest,
    request: Request,
    db: Session = Depends(get_db),
    admin: StaffUser = Depends(require_admin_csrf),
):
    existing = db.execute(
        select(StaffUser).where(StaffUser.username == body.username.strip())
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail="May gumagamit na ng username na ito.")

    role = db.execute(select(Role).where(Role.name == body.role_name)).scalar_one_or_none()
    if not role:
        raise HTTPException(status_code=400, detail="Hindi wasto ang napiling role.")

    new_user = StaffUser(
        username=body.username.strip(),
        full_name=body.full_name.strip(),
        email=body.email.strip() if body.email else None,
        password_hash=hash_password(body.password),
        role_id=role.id,
        is_active=True,
    )
    db.add(new_user)
    db.flush()

    log_audit(
        db,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_CREATED_USER",
        target_type="staff_user",
        target_id=str(new_user.id),
        details={"username": new_user.username, "role": body.role_name},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"id": new_user.id, "username": new_user.username, "role": body.role_name}


@router.patch("/users/{user_id}")
def update_user(
    user_id: int,
    body: UpdateStaffUserRequest,
    request: Request,
    db: Session = Depends(get_db),
    admin: StaffUser = Depends(require_admin_csrf),
):
    target = db.execute(
        select(StaffUser).options(joinedload(StaffUser.role)).where(StaffUser.id == user_id)
    ).scalar_one_or_none()
    if not target:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang user.")

    if target.id == admin.id and body.is_active is False:
        raise HTTPException(status_code=400, detail="Hindi maaaring i-deactivate ang sariling admin account.")

    if body.full_name is not None:
        target.full_name = body.full_name.strip()
    if body.email is not None:
        target.email = body.email.strip() or None
    if body.role_name is not None:
        role = db.execute(select(Role).where(Role.name == body.role_name)).scalar_one_or_none()
        if not role:
            raise HTTPException(status_code=400, detail="Hindi wasto ang role.")
        target.role_id = role.id
    if body.is_active is not None:
        target.is_active = body.is_active
    if body.new_password:
        target.password_hash = hash_password(body.new_password)

    log_audit(
        db,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_UPDATED_USER",
        target_type="staff_user",
        target_id=str(target.id),
        details={"is_active": target.is_active},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"ok": True}


# --- Document Types & Requirements ---
@router.get("/requirements")
def list_all_requirements(
    db: Session = Depends(get_db),
    admin: StaffUser = Depends(require_admin),
):
    doc_types = db.execute(select(DocumentType).order_by(DocumentType.id)).scalars().all()
    reqs = db.execute(
        select(DocumentRequirement).order_by(DocumentRequirement.document_type_id, DocumentRequirement.sort_order)
    ).scalars().all()
    return {
        "document_types": [
            {"id": dt.id, "code": dt.code, "name_fil": dt.name_fil, "name_en": dt.name_en}
            for dt in doc_types
        ],
        "items": [
            {
                "id": r.id,
                "document_type_id": r.document_type_id,
                "title_fil": r.title_fil,
                "title_en": r.title_en,
                "details_fil": r.details_fil,
                "details_en": r.details_en,
                "is_placeholder": r.is_placeholder,
                "sort_order": r.sort_order,
                "is_active": r.is_active,
            }
            for r in reqs
        ],
    }


@router.post("/requirements", status_code=status.HTTP_201_CREATED)
def create_requirement(
    body: RequirementPayload,
    request: Request,
    db: Session = Depends(get_db),
    admin: StaffUser = Depends(require_admin_csrf),
):
    req = DocumentRequirement(**body.model_dump())
    db.add(req)
    db.flush()
    log_audit(
        db,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_CREATED_REQUIREMENT",
        target_type="document_requirement",
        target_id=str(req.id),
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"id": req.id}


@router.put("/requirements/{req_id}")
def update_requirement(
    req_id: int,
    body: RequirementPayload,
    request: Request,
    db: Session = Depends(get_db),
    admin: StaffUser = Depends(require_admin_csrf),
):
    req = db.execute(select(DocumentRequirement).where(DocumentRequirement.id == req_id)).scalar_one_or_none()
    if not req:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang requirement.")
    for k, v in body.model_dump().items():
        setattr(req, k, v)
    log_audit(
        db,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_UPDATED_REQUIREMENT",
        target_type="document_requirement",
        target_id=str(req.id),
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"ok": True}


@router.delete("/requirements/{req_id}")
def delete_requirement(
    req_id: int,
    request: Request,
    db: Session = Depends(get_db),
    admin: StaffUser = Depends(require_admin_csrf),
):
    req = db.execute(select(DocumentRequirement).where(DocumentRequirement.id == req_id)).scalar_one_or_none()
    if not req:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang requirement.")
    db.delete(req)
    log_audit(
        db,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_DELETED_REQUIREMENT",
        target_type="document_requirement",
        target_id=str(req_id),
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"ok": True}


# --- Form Templates & Official PDF Upload ---
@router.get("/templates")
def list_templates(
    db: Session = Depends(get_db),
    admin: StaffUser = Depends(require_admin),
):
    templates = db.execute(
        select(FormTemplate)
        .options(joinedload(FormTemplate.document_type), joinedload(FormTemplate.fields))
        .order_by(FormTemplate.document_type_id, FormTemplate.id)
    ).unique().scalars().all()
    return {
        "items": [
            {
                "id": t.id,
                "document_type_id": t.document_type_id,
                "document_code": t.document_type.code if t.document_type else "",
                "name": t.name,
                "version": t.version,
                "paper_size": t.paper_size,
                "has_official_pdf": bool(t.official_pdf_path and Path(t.official_pdf_path).is_file()),
                "is_sample_template": t.is_sample_template,
                "is_active": t.is_active,
                "field_count": len(t.fields),
                "updated_at": t.updated_at,
            }
            for t in templates
        ]
    }


@router.post("/templates", status_code=status.HTTP_201_CREATED)
def create_template(
    body: TemplatePayload,
    request: Request,
    db: Session = Depends(get_db),
    admin: StaffUser = Depends(require_admin_csrf),
):
    tpl = FormTemplate(**body.model_dump(), created_by=admin.id)
    db.add(tpl)
    db.flush()
    log_audit(
        db,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_CREATED_TEMPLATE",
        target_type="form_template",
        target_id=str(tpl.id),
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"id": tpl.id}


@router.put("/templates/{template_id}")
def update_template(
    template_id: int,
    body: TemplatePayload,
    request: Request,
    db: Session = Depends(get_db),
    admin: StaffUser = Depends(require_admin_csrf),
):
    tpl = db.execute(select(FormTemplate).where(FormTemplate.id == template_id)).scalar_one_or_none()
    if not tpl:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang template.")
    for k, v in body.model_dump().items():
        setattr(tpl, k, v)
    log_audit(
        db,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_UPDATED_TEMPLATE",
        target_type="form_template",
        target_id=str(tpl.id),
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"ok": True}


@router.post("/templates/{template_id}/upload-pdf")
async def upload_official_template_pdf(
    template_id: int,
    request: Request,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    admin: StaffUser = Depends(require_admin_csrf),
    settings: Settings = Depends(get_settings),
):
    tpl = db.execute(select(FormTemplate).where(FormTemplate.id == template_id)).scalar_one_or_none()
    if not tpl:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang template.")

    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="PDF file lamang po ang tinatanggap.")

    data = await file.read(MAX_TEMPLATE_PDF_BYTES + 1)
    if len(data) > MAX_TEMPLATE_PDF_BYTES or not data.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="Hindi wastong PDF o lumampas sa 10MB limit.")

    dest = settings.template_dir_path / f"official_template_{tpl.id}.pdf"
    dest.write_bytes(data)

    tpl.official_pdf_path = str(dest)
    tpl.is_sample_template = False

    log_audit(
        db,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_UPLOADED_OFFICIAL_PDF",
        target_type="form_template",
        target_id=str(tpl.id),
        details={"file_size": len(data)},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"ok": True, "is_sample_template": False}


# --- Form Fields & Validation Rules Management ---
@router.get("/templates/{template_id}/fields")
def list_template_fields(
    template_id: int,
    db: Session = Depends(get_db),
    admin: StaffUser = Depends(require_admin),
):
    fields = db.execute(
        select(FormField)
        .where(FormField.template_id == template_id)
        .order_by(FormField.sort_order, FormField.id)
    ).scalars().all()
    return {
        "items": [
            {
                "id": f.id,
                "template_id": f.template_id,
                "field_key": f.field_key,
                "label_fil": f.label_fil,
                "label_en": f.label_en,
                "question_fil": f.question_fil,
                "question_en": f.question_en,
                "hint_fil": f.hint_fil,
                "hint_en": f.hint_en,
                "field_type": f.field_type,
                "is_required": f.is_required,
                "requires_confirmation": f.requires_confirmation,
                "validation_rules": f.validation_rules,
                "pdf_layout": f.pdf_layout,
                "sort_order": f.sort_order,
                "is_active": f.is_active,
            }
            for f in fields
        ]
    }


@router.post("/templates/{template_id}/fields", status_code=status.HTTP_201_CREATED)
def create_template_field(
    template_id: int,
    body: FormFieldPayload,
    request: Request,
    db: Session = Depends(get_db),
    admin: StaffUser = Depends(require_admin_csrf),
):
    tpl = db.execute(select(FormTemplate).where(FormTemplate.id == template_id)).scalar_one_or_none()
    if not tpl:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang template.")
    existing = db.execute(
        select(FormField).where(FormField.template_id == template_id, FormField.field_key == body.field_key)
    ).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail="May field na gumagamit ng field_key na ito sa template.")

    fld = FormField(template_id=template_id, **body.model_dump())
    db.add(fld)
    db.flush()
    log_audit(
        db,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_CREATED_FIELD",
        target_type="form_field",
        target_id=str(fld.id),
        details={"template_id": template_id, "field_key": fld.field_key},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"id": fld.id}


@router.put("/fields/{field_id}")
def update_field(
    field_id: int,
    body: FormFieldPayload,
    request: Request,
    db: Session = Depends(get_db),
    admin: StaffUser = Depends(require_admin_csrf),
):
    fld = db.execute(select(FormField).where(FormField.id == field_id)).scalar_one_or_none()
    if not fld:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang field.")
    for k, v in body.model_dump().items():
        setattr(fld, k, v)
    log_audit(
        db,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_UPDATED_FIELD",
        target_type="form_field",
        target_id=str(fld.id),
        details={"field_key": fld.field_key},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"ok": True}


@router.delete("/fields/{field_id}")
def delete_field(
    field_id: int,
    request: Request,
    db: Session = Depends(get_db),
    admin: StaffUser = Depends(require_admin_csrf),
):
    fld = db.execute(select(FormField).where(FormField.id == field_id)).scalar_one_or_none()
    if not fld:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang field.")
    db.delete(fld)
    log_audit(
        db,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_DELETED_FIELD",
        target_type="form_field",
        target_id=str(field_id),
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"ok": True}


# --- Language & System Labels ---
@router.get("/labels")
def list_labels(
    db: Session = Depends(get_db),
    admin: StaffUser = Depends(require_admin),
):
    labels = db.execute(select(SystemLabel).order_by(SystemLabel.category, SystemLabel.label_key)).scalars().all()
    return {
        "items": [
            {
                "id": lbl.id,
                "label_key": lbl.label_key,
                "category": lbl.category,
                "text_fil": lbl.text_fil,
                "text_en": lbl.text_en,
                "updated_at": lbl.updated_at,
            }
            for lbl in labels
        ]
    }


@router.put("/labels/{label_id}")
def update_label(
    label_id: int,
    body: SystemLabelUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
    admin: StaffUser = Depends(require_admin_csrf),
):
    lbl = db.execute(select(SystemLabel).where(SystemLabel.id == label_id)).scalar_one_or_none()
    if not lbl:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang label.")
    lbl.text_fil = body.text_fil.strip()
    lbl.text_en = body.text_en.strip()
    log_audit(
        db,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_UPDATED_LABEL",
        target_type="system_label",
        target_id=lbl.label_key,
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"ok": True}


# --- Audit Logs, Reports & Privacy Cleanup ---
@router.get("/audit-logs")
def admin_audit_logs(
    action: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    admin: StaffUser = Depends(require_admin),
):
    stmt = select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit)
    if action:
        stmt = stmt.where(AuditLog.action.ilike(f"%{action.strip()}%"))
    logs = db.execute(stmt).scalars().all()
    return {
        "items": [
            {
                "id": l.id,
                "actor_user_id": l.actor_user_id,
                "actor_role": l.actor_role,
                "action": l.action,
                "target_type": l.target_type,
                "target_id": l.target_id,
                "details": l.details,
                "ip_address": l.ip_address,
                "created_at": l.created_at,
            }
            for l in logs
        ]
    }


@router.get("/reports")
def admin_reports(
    db: Session = Depends(get_db),
    admin: StaffUser = Depends(require_admin),
    settings: Settings = Depends(get_settings),
):
    total_sessions = db.execute(select(func.count(RequestSession.id))).scalar_one()
    purged_sessions = db.execute(
        select(func.count(RequestSession.id)).where(RequestSession.status == "purged")
    ).scalar_one()

    by_input_mode = db.execute(
        select(RequestSession.input_mode, func.count(RequestSession.id)).group_by(RequestSession.input_mode)
    ).all()
    by_language = db.execute(
        select(RequestSession.language, func.count(RequestSession.id)).group_by(RequestSession.language)
    ).all()
    by_review = db.execute(
        select(RequestSession.review_status, func.count(RequestSession.id)).group_by(RequestSession.review_status)
    ).all()
    by_doc_type = db.execute(
        select(DocumentType.code, func.count(RequestSession.id))
        .join(FormTemplate, FormTemplate.document_type_id == DocumentType.id)
        .join(RequestSession, RequestSession.template_id == FormTemplate.id)
        .group_by(DocumentType.code)
    ).all()

    avg_resident_rating = db.execute(
        select(func.avg(Feedback.rating)).where(Feedback.source_role == "resident")
    ).scalar_one()
    total_validation_flags = db.execute(select(func.count(ValidationFlag.id))).scalar_one()

    return {
        "total_sessions": total_sessions,
        "purged_sessions": purged_sessions,
        "by_input_mode": {k: v for k, v in by_input_mode},
        "by_language": {k: v for k, v in by_language},
        "by_review_status": {k: v for k, v in by_review},
        "by_document_type": {k: v for k, v in by_doc_type},
        "avg_resident_rating": round(float(avg_resident_rating), 2) if avg_resident_rating else None,
        "total_validation_flags": total_validation_flags,
        "ai_integration": {
            "provider": settings.active_ai_provider,
            "configured": settings.active_ai_provider != "none",
            "model": settings.active_ai_model,
        },
    }


@router.post("/cleanup")
def trigger_privacy_cleanup(
    request: Request,
    db: Session = Depends(get_db),
    admin: StaffUser = Depends(require_admin_csrf),
):
    count = run_expired_session_cleanup(db, actor_role="admin", actor_user_id=admin.id)
    log_audit(
        db,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_TRIGGERED_CLEANUP",
        target_type="system",
        details={"purged_count": count},
        ip_address=request.client.host if request.client else None,
    )
    db.commit()
    return {"purged_count": count}


@router.post("/sessions/{reference_code}/purge")
def purge_specific_session(
    reference_code: str,
    request: Request,
    db: Session = Depends(get_db),
    admin: StaffUser = Depends(require_admin_csrf),
):
    sess = db.execute(
        select(RequestSession).where(RequestSession.reference_code == reference_code.strip())
    ).scalar_one_or_none()
    if not sess:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang session.")
    purged = purge_session_personal_data(
        db,
        sess,
        actor_role="admin",
        actor_user_id=admin.id,
        reason="admin_manual_purge",
    )
    db.commit()
    return {"purged": purged}
