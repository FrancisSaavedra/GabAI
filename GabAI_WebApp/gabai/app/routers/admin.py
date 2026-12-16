"""Administrator Dashboard API endpoints (RBAC: admin only)."""

from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import psycopg
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.config import Settings, get_settings
from app.db import (
    Row,
    fetch_all,
    fetch_one,
    fetch_scalar,
    get_db,
    insert_returning_id,
    normalize_dsn,
)
from app.schemas import (
    CreateStaffUserRequest,
    DbPrivilegeRequest,
    DbRoleCreateRequest,
    FormFieldPayload,
    RequirementPayload,
    SystemLabelUpdateRequest,
    TemplatePayload,
    UpdateStaffUserRequest,
)
from app.security import hash_password, require_admin, require_admin_csrf
from app.services.audit import log_audit, resolve_details
from app.services.cleanup import purge_session_personal_data, run_expired_session_cleanup

router = APIRouter(prefix="/api/admin", tags=["admin"])

MAX_TEMPLATE_PDF_BYTES = 10 * 1024 * 1024


@router.get("/users")
def list_users(
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin),
):
    users = fetch_all(
        conn,
        """
        SELECT u.id, u.username, u.full_name, u.email, r.name AS role_name,
               u.is_active, u.last_login_at, u.created_at
        FROM staff_users u
        JOIN roles r ON r.id = u.role_id
        ORDER BY u.id
        """,
    )
    return {
        "items": [
            {
                "id": u.id,
                "username": u.username,
                "full_name": u.full_name,
                "email": u.email,
                "role": u.role_name,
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
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin_csrf),
):
    existing = fetch_one(
        conn, "SELECT id FROM staff_users WHERE username = %s", (body.username.strip(),)
    )
    if existing:
        raise HTTPException(status_code=409, detail="May gumagamit na ng username na ito.")

    role = fetch_one(conn, "SELECT id FROM roles WHERE name = %s", (body.role_name,))
    if not role:
        raise HTTPException(status_code=400, detail="Hindi wasto ang napiling role.")

    username = body.username.strip()
    new_user_id = insert_returning_id(
        conn,
        """
        INSERT INTO staff_users
            (username, full_name, email, password_hash, role_id, is_active, created_at, updated_at)
        VALUES (%s, %s, %s, %s, %s, true, now(), now())
        RETURNING id
        """,
        (
            username,
            body.full_name.strip(),
            body.email.strip() if body.email else None,
            hash_password(body.password),
            role.id,
        ),
    )

    log_audit(
        conn,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_CREATED_USER",
        target_type="staff_user",
        target_id=str(new_user_id),
        details={"username": username, "role": body.role_name},
        ip_address=request.client.host if request.client else None,
    )
    conn.commit()
    return {"id": new_user_id, "username": username, "role": body.role_name}


@router.patch("/users/{user_id}")
def update_user(
    user_id: int,
    body: UpdateStaffUserRequest,
    request: Request,
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin_csrf),
):
    target = fetch_one(conn, "SELECT * FROM staff_users WHERE id = %s", (user_id,))
    if not target:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang user.")

    if target.id == admin.id and body.is_active is False:
        raise HTTPException(status_code=400, detail="Hindi maaaring i-deactivate ang sariling admin account.")

    set_clauses: list[str] = []
    params: list = []
    if body.full_name is not None:
        set_clauses.append("full_name = %s")
        params.append(body.full_name.strip())
    if body.email is not None:
        set_clauses.append("email = %s")
        params.append(body.email.strip() or None)
    if body.role_name is not None:
        role = fetch_one(conn, "SELECT id FROM roles WHERE name = %s", (body.role_name,))
        if not role:
            raise HTTPException(status_code=400, detail="Hindi wasto ang role.")
        set_clauses.append("role_id = %s")
        params.append(role.id)
    if body.is_active is not None:
        set_clauses.append("is_active = %s")
        params.append(body.is_active)
    if body.new_password:
        set_clauses.append("password_hash = %s")
        params.append(hash_password(body.new_password))

    new_is_active = body.is_active if body.is_active is not None else target.is_active
    if set_clauses:
        set_clauses.append("updated_at = now()")
        params.append(target.id)
        conn.execute(
            f"UPDATE staff_users SET {', '.join(set_clauses)} WHERE id = %s", tuple(params)
        )

    log_audit(
        conn,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_UPDATED_USER",
        target_type="staff_user",
        target_id=str(target.id),
        details={"is_active": new_is_active},
        ip_address=request.client.host if request.client else None,
    )
    conn.commit()
    return {"ok": True}


@router.get("/requirements")
def list_all_requirements(
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin),
):
    doc_types = fetch_all(
        conn, "SELECT id, code, name_fil, name_en FROM document_types ORDER BY id"
    )
    reqs = fetch_all(
        conn,
        """
        SELECT id, document_type_id, title_fil, title_en, details_fil, details_en,
               is_placeholder, sort_order, is_active
        FROM document_requirements
        ORDER BY document_type_id, sort_order
        """,
    )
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
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin_csrf),
):
    req_id = insert_returning_id(
        conn,
        """
        INSERT INTO document_requirements
            (document_type_id, title_fil, title_en, details_fil, details_en,
             is_placeholder, sort_order, is_active, created_at, updated_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now(), now())
        RETURNING id
        """,
        (
            body.document_type_id,
            body.title_fil,
            body.title_en,
            body.details_fil,
            body.details_en,
            body.is_placeholder,
            body.sort_order,
            body.is_active,
        ),
    )
    log_audit(
        conn,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_CREATED_REQUIREMENT",
        target_type="document_requirement",
        target_id=str(req_id),
        ip_address=request.client.host if request.client else None,
    )
    conn.commit()
    return {"id": req_id}


@router.put("/requirements/{req_id}")
def update_requirement(
    req_id: int,
    body: RequirementPayload,
    request: Request,
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin_csrf),
):
    req = fetch_one(conn, "SELECT id FROM document_requirements WHERE id = %s", (req_id,))
    if not req:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang requirement.")
    conn.execute(
        """
        UPDATE document_requirements
        SET document_type_id = %s, title_fil = %s, title_en = %s, details_fil = %s,
            details_en = %s, is_placeholder = %s, sort_order = %s, is_active = %s,
            updated_at = now()
        WHERE id = %s
        """,
        (
            body.document_type_id,
            body.title_fil,
            body.title_en,
            body.details_fil,
            body.details_en,
            body.is_placeholder,
            body.sort_order,
            body.is_active,
            req.id,
        ),
    )
    log_audit(
        conn,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_UPDATED_REQUIREMENT",
        target_type="document_requirement",
        target_id=str(req.id),
        ip_address=request.client.host if request.client else None,
    )
    conn.commit()
    return {"ok": True}


@router.delete("/requirements/{req_id}")
def delete_requirement(
    req_id: int,
    request: Request,
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin_csrf),
):
    req = fetch_one(conn, "SELECT id FROM document_requirements WHERE id = %s", (req_id,))
    if not req:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang requirement.")
    conn.execute("DELETE FROM document_requirements WHERE id = %s", (req_id,))
    log_audit(
        conn,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_DELETED_REQUIREMENT",
        target_type="document_requirement",
        target_id=str(req_id),
        ip_address=request.client.host if request.client else None,
    )
    conn.commit()
    return {"ok": True}


@router.get("/templates")
def list_templates(
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin),
):
    templates = fetch_all(
        conn, "SELECT * FROM form_templates ORDER BY document_type_id, id"
    )
    for tpl in templates:
        tpl.document_type = fetch_one(
            conn, "SELECT * FROM document_types WHERE id = %s", (tpl.document_type_id,)
        )
        tpl.fields = fetch_all(
            conn,
            "SELECT * FROM form_fields WHERE template_id = %s ORDER BY sort_order, id",
            (tpl.id,),
        )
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
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin_csrf),
):
    tpl_id = insert_returning_id(
        conn,
        """
        INSERT INTO form_templates
            (document_type_id, name, version, paper_size, is_sample_template, is_active,
             created_by, created_at, updated_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, now(), now())
        RETURNING id
        """,
        (
            body.document_type_id,
            body.name,
            body.version,
            body.paper_size,
            body.is_sample_template,
            body.is_active,
            admin.id,
        ),
    )
    log_audit(
        conn,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_CREATED_TEMPLATE",
        target_type="form_template",
        target_id=str(tpl_id),
        ip_address=request.client.host if request.client else None,
    )
    conn.commit()
    return {"id": tpl_id}


@router.put("/templates/{template_id}")
def update_template(
    template_id: int,
    body: TemplatePayload,
    request: Request,
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin_csrf),
):
    tpl = fetch_one(conn, "SELECT id FROM form_templates WHERE id = %s", (template_id,))
    if not tpl:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang template.")
    conn.execute(
        """
        UPDATE form_templates
        SET document_type_id = %s, name = %s, version = %s, paper_size = %s,
            is_sample_template = %s, is_active = %s, updated_at = now()
        WHERE id = %s
        """,
        (
            body.document_type_id,
            body.name,
            body.version,
            body.paper_size,
            body.is_sample_template,
            body.is_active,
            tpl.id,
        ),
    )
    log_audit(
        conn,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_UPDATED_TEMPLATE",
        target_type="form_template",
        target_id=str(tpl.id),
        ip_address=request.client.host if request.client else None,
    )
    conn.commit()
    return {"ok": True}


@router.post("/templates/{template_id}/upload-pdf")
async def upload_official_template_pdf(
    template_id: int,
    request: Request,
    file: UploadFile = File(...),
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin_csrf),
    settings: Settings = Depends(get_settings),
):
    tpl = fetch_one(conn, "SELECT id FROM form_templates WHERE id = %s", (template_id,))
    if not tpl:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang template.")

    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="PDF file lamang po ang tinatanggap.")

    data = await file.read(MAX_TEMPLATE_PDF_BYTES + 1)
    if len(data) > MAX_TEMPLATE_PDF_BYTES or not data.startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="Hindi wastong PDF o lumampas sa 10MB limit.")

    dest = settings.template_dir_path / f"official_template_{tpl.id}.pdf"
    dest.write_bytes(data)

    conn.execute(
        """
        UPDATE form_templates
        SET official_pdf_path = %s, is_sample_template = false, updated_at = now()
        WHERE id = %s
        """,
        (str(dest), tpl.id),
    )

    log_audit(
        conn,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_UPLOADED_OFFICIAL_PDF",
        target_type="form_template",
        target_id=str(tpl.id),
        details={"file_size": len(data)},
        ip_address=request.client.host if request.client else None,
    )
    conn.commit()
    return {"ok": True, "is_sample_template": False}


@router.get("/templates/{template_id}/fields")
def list_template_fields(
    template_id: int,
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin),
):
    fields = fetch_all(
        conn,
        """
        SELECT id, template_id, field_key, label_fil, label_en, question_fil, question_en,
               hint_fil, hint_en, field_type, is_required, requires_confirmation,
               validation_rules, pdf_layout, sort_order, is_active
        FROM form_fields
        WHERE template_id = %s
        ORDER BY sort_order, id
        """,
        (template_id,),
    )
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
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin_csrf),
):
    tpl = fetch_one(conn, "SELECT id FROM form_templates WHERE id = %s", (template_id,))
    if not tpl:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang template.")
    existing = fetch_one(
        conn,
        "SELECT id FROM form_fields WHERE template_id = %s AND field_key = %s",
        (template_id, body.field_key),
    )
    if existing:
        raise HTTPException(status_code=409, detail="May field na gumagamit ng field_key na ito sa template.")

    fld_id = insert_returning_id(
        conn,
        """
        INSERT INTO form_fields
            (template_id, field_key, label_fil, label_en, question_fil, question_en,
             hint_fil, hint_en, field_type, is_required, requires_confirmation,
             validation_rules, pdf_layout, sort_order, is_active, created_at, updated_at)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now(), now())
        RETURNING id
        """,
        (
            template_id,
            body.field_key,
            body.label_fil,
            body.label_en,
            body.question_fil,
            body.question_en,
            body.hint_fil,
            body.hint_en,
            body.field_type,
            body.is_required,
            body.requires_confirmation,
            Jsonb(body.validation_rules),
            Jsonb(body.pdf_layout),
            body.sort_order,
            body.is_active,
        ),
    )
    log_audit(
        conn,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_CREATED_FIELD",
        target_type="form_field",
        target_id=str(fld_id),
        details={"template_id": template_id, "field_key": body.field_key},
        ip_address=request.client.host if request.client else None,
    )
    conn.commit()
    return {"id": fld_id}


@router.put("/fields/{field_id}")
def update_field(
    field_id: int,
    body: FormFieldPayload,
    request: Request,
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin_csrf),
):
    fld = fetch_one(conn, "SELECT id FROM form_fields WHERE id = %s", (field_id,))
    if not fld:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang field.")
    conn.execute(
        """
        UPDATE form_fields
        SET field_key = %s, label_fil = %s, label_en = %s, question_fil = %s, question_en = %s,
            hint_fil = %s, hint_en = %s, field_type = %s, is_required = %s,
            requires_confirmation = %s, validation_rules = %s, pdf_layout = %s,
            sort_order = %s, is_active = %s, updated_at = now()
        WHERE id = %s
        """,
        (
            body.field_key,
            body.label_fil,
            body.label_en,
            body.question_fil,
            body.question_en,
            body.hint_fil,
            body.hint_en,
            body.field_type,
            body.is_required,
            body.requires_confirmation,
            Jsonb(body.validation_rules),
            Jsonb(body.pdf_layout),
            body.sort_order,
            body.is_active,
            fld.id,
        ),
    )
    log_audit(
        conn,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_UPDATED_FIELD",
        target_type="form_field",
        target_id=str(fld.id),
        details={"field_key": body.field_key},
        ip_address=request.client.host if request.client else None,
    )
    conn.commit()
    return {"ok": True}


@router.delete("/fields/{field_id}")
def delete_field(
    field_id: int,
    request: Request,
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin_csrf),
):
    fld = fetch_one(conn, "SELECT id FROM form_fields WHERE id = %s", (field_id,))
    if not fld:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang field.")
    conn.execute("DELETE FROM form_fields WHERE id = %s", (field_id,))
    log_audit(
        conn,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_DELETED_FIELD",
        target_type="form_field",
        target_id=str(field_id),
        ip_address=request.client.host if request.client else None,
    )
    conn.commit()
    return {"ok": True}


@router.get("/labels")
def list_labels(
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin),
):
    labels = fetch_all(
        conn,
        """
        SELECT id, label_key, category, text_fil, text_en, updated_at
        FROM system_labels
        ORDER BY category, label_key
        """,
    )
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
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin_csrf),
):
    lbl = fetch_one(conn, "SELECT id, label_key FROM system_labels WHERE id = %s", (label_id,))
    if not lbl:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang label.")
    conn.execute(
        "UPDATE system_labels SET text_fil = %s, text_en = %s, updated_at = now() WHERE id = %s",
        (body.text_fil.strip(), body.text_en.strip(), lbl.id),
    )
    log_audit(
        conn,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_UPDATED_LABEL",
        target_type="system_label",
        target_id=lbl.label_key,
        ip_address=request.client.host if request.client else None,
    )
    conn.commit()
    return {"ok": True}


@router.get("/audit-log-actions")
def admin_audit_log_actions(
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin),
):
    """Distinct audit actions with row counts, used to populate the UI filter."""
    rows = fetch_all(
        conn,
        """
        SELECT action, count(*) AS total
        FROM audit_log
        GROUP BY action
        ORDER BY count(*) DESC
        """,
    )
    return {"items": [{"action": r.action, "count": r.total} for r in rows]}


@router.get("/audit-logs")
def admin_audit_logs(
    action: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin),
):
    """Paginated, filterable view over the DBA-owned gabai.audit_log table."""
    filters: list[str] = []
    params: list = []
    if action and action.strip():
        filters.append("action = %s")
        params.append(action.strip().upper())
    where = f"WHERE {' AND '.join(filters)}" if filters else ""

    total = fetch_scalar(conn, f"SELECT count(*) FROM audit_log {where}", tuple(params))
    logs = fetch_all(
        conn,
        f"""
        SELECT audit_id, action, entity_name, entity_id, occurred_at, metadata
        FROM audit_log
        {where}
        ORDER BY occurred_at DESC
        LIMIT %s OFFSET %s
        """,
        (*params, page_size, (page - 1) * page_size),
    )

    pages = max(1, (total + page_size - 1) // page_size)
    return {
        "items": [
            {
                "id": l.audit_id,
                "actor_user_id": (l.metadata or {}).get("app_actor_user_id"),
                "actor_role": _audit_actor_role(l.metadata or {}),
                "action": l.action,
                "target_type": l.entity_name,
                "target_id": l.entity_id,
                "details": resolve_details((l.metadata or {}).get("details"), _audit_actor_role(l.metadata or {})),
                "ip_address": (l.metadata or {}).get("ip_address"),
                "created_at": l.occurred_at,
            }
            for l in logs
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": pages,
    }


def _audit_actor_role(metadata: dict) -> str:
    """Read the app actor role from the audit metadata column."""
    return metadata.get("actor_role") or metadata.get("app_actor_role") or ""


@router.get("/reports")
def admin_reports(
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin),
    settings: Settings = Depends(get_settings),
):
    total_sessions = fetch_scalar(conn, "SELECT count(*) FROM request_sessions")
    purged_sessions = fetch_scalar(
        conn, "SELECT count(*) FROM request_sessions WHERE status = 'purged'"
    )

    by_input_mode = fetch_all(
        conn,
        "SELECT input_mode, count(*) AS total FROM request_sessions GROUP BY input_mode",
    )
    by_language = fetch_all(
        conn,
        "SELECT language, count(*) AS total FROM request_sessions GROUP BY language",
    )
    by_review = fetch_all(
        conn,
        "SELECT review_status, count(*) AS total FROM request_sessions GROUP BY review_status",
    )
    by_doc_type = fetch_all(
        conn,
        """
        SELECT dt.code AS code, count(*) AS total
        FROM document_types dt
        JOIN form_templates ft ON ft.document_type_id = dt.id
        JOIN request_sessions rs ON rs.template_id = ft.id
        GROUP BY dt.code
        """,
    )

    avg_resident_rating = fetch_scalar(
        conn, "SELECT avg(rating) FROM feedback WHERE source_role = 'resident'"
    )
    total_validation_flags = fetch_scalar(conn, "SELECT count(*) FROM validation_flags")

    return {
        "total_sessions": total_sessions,
        "purged_sessions": purged_sessions,
        "by_input_mode": {r.input_mode: r.total for r in by_input_mode},
        "by_language": {r.language: r.total for r in by_language},
        "by_review_status": {r.review_status: r.total for r in by_review},
        "by_document_type": {r.code: r.total for r in by_doc_type},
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
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin_csrf),
):
    count = run_expired_session_cleanup(conn, actor_role="admin", actor_user_id=admin.id)
    log_audit(
        conn,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_TRIGGERED_CLEANUP",
        target_type="system",
        details={"purged_count": count},
        ip_address=request.client.host if request.client else None,
    )
    conn.commit()
    return {"purged_count": count}


@router.post("/sessions/{reference_code}/purge")
def purge_specific_session(
    reference_code: str,
    request: Request,
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin_csrf),
):
    sess = fetch_one(
        conn,
        "SELECT * FROM request_sessions WHERE reference_code = %s",
        (reference_code.strip(),),
    )
    if not sess:
        raise HTTPException(status_code=404, detail="Hindi mahanap ang session.")
    purged = purge_session_personal_data(
        conn,
        sess,
        actor_role="admin",
        actor_user_id=admin.id,
        reason="admin_manual_purge",
    )
    conn.commit()
    return {"purged": purged}


DBA_SCHEMAS = ("gabai", "gabai_app")
_DBA_SCHEMAS_SQL = ", ".join(f"'{s}'" for s in DBA_SCHEMAS)

DB_PRIVILEGES_BY_KIND = {
    "SCHEMA": ("USAGE", "CREATE"),
    "ALL_TABLES": ("SELECT", "INSERT", "UPDATE", "DELETE"),
    "TABLE": ("SELECT", "INSERT", "UPDATE", "DELETE"),
    "ALL_SEQUENCES": ("USAGE", "SELECT", "UPDATE"),
    "SEQUENCE": ("USAGE", "SELECT", "UPDATE"),
}


def _quote_ident(name: str) -> str:
    """Double-quote an already-validated SQL identifier."""
    return '"' + name.replace('"', '""') + '"'


def _role_exists(conn: psycopg.Connection, name: str) -> bool:
    return fetch_scalar(conn, "SELECT 1 FROM pg_roles WHERE rolname = %s", (name,)) is not None


def _build_privilege_sql(action: str, body: DbPrivilegeRequest) -> str:
    """Build a validated GRANT/REVOKE statement for the request (no execution)."""
    allowed = DB_PRIVILEGES_BY_KIND[body.kind]
    privs = [p.upper() for p in body.privileges]
    invalid = [p for p in privs if p not in allowed]
    if invalid:
        raise HTTPException(
            status_code=400, detail=f"Invalid privilege(s) for {body.kind}: {', '.join(invalid)}."
        )

    schema = _quote_ident(body.schema_name)
    if body.kind == "SCHEMA":
        target = f"SCHEMA {schema}"
    elif body.kind == "ALL_TABLES":
        target = f"ALL TABLES IN SCHEMA {schema}"
    elif body.kind == "ALL_SEQUENCES":
        target = f"ALL SEQUENCES IN SCHEMA {schema}"
    elif body.kind == "TABLE":
        if not body.object_name:
            raise HTTPException(status_code=400, detail="Select a table to apply the privilege to.")
        target = f"TABLE {schema}.{_quote_ident(body.object_name)}"
    else:
        if not body.object_name:
            raise HTTPException(status_code=400, detail="Select a sequence to apply the privilege to.")
        target = f"SEQUENCE {schema}.{_quote_ident(body.object_name)}"

    verb = "GRANT" if action == "GRANT" else "REVOKE"
    preposition = " TO " if action == "GRANT" else " FROM "
    return f"{verb} {', '.join(privs)} ON {target}{preposition}{_quote_ident(body.role)}"


def _apply_privilege_change(
    conn: psycopg.Connection,
    body: DbPrivilegeRequest,
    request: Request,
    admin: Row,
    action: str,
    dry_run: bool,
) -> dict:
    if not _role_exists(conn, body.role):
        raise HTTPException(status_code=404, detail=f"Role '{body.role}' does not exist.")
    sql = _build_privilege_sql(action, body)
    if dry_run:
        return {"ok": True, "dry_run": True, "sql": sql}
    try:
        conn.execute(sql)
    except Exception as exc:
        conn.rollback()
        raise HTTPException(status_code=400, detail=f"PostgreSQL error: {exc}") from exc
    log_audit(
        conn,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_DB_GRANTED" if action == "GRANT" else "ADMIN_DB_REVOKED",
        target_type="db_role",
        target_id=body.role,
        details={"sql": sql},
        ip_address=request.client.host if request.client else None,
    )
    conn.commit()
    return {"ok": True, "sql": sql}


@router.get("/db/roles")
def list_db_roles(
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin),
):
    rows = fetch_all(
        conn,
        """
        SELECT rolname, rolcanlogin, rolsuper, rolcreaterole, rolcreatedb, rolconnlimit
        FROM pg_roles
        WHERE rolname !~ '^pg_'
        ORDER BY rolsuper DESC, rolname
        """,
    )
    return {
        "items": [
            {
                "name": r.rolname,
                "can_login": r.rolcanlogin,
                "is_super": r.rolsuper,
                "can_create_db": r.rolcreatedb,
                "can_create_role": r.rolcreaterole,
                "conn_limit": r.rolconnlimit,
            }
            for r in rows
        ]
    }


@router.get("/db/objects")
def list_db_objects(
    schema_name: str = Query(..., pattern="^(gabai|gabai_app)$"),
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin),
):
    rows = fetch_all(
        conn,
        """
        SELECT c.relname AS name, c.relkind AS kind
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = %s AND c.relkind IN ('r', 'p', 'v', 'm', 'S')
        ORDER BY c.relname
        """,
        (schema_name,),
    )
    return {
        "schema": schema_name,
        "tables": [r.name for r in rows if r.kind in ("r", "p", "v", "m")],
        "sequences": [r.name for r in rows if r.kind == "S"],
    }


@router.get("/db/privileges")
def get_db_role_privileges(
    role: str = Query(..., min_length=1, max_length=63),
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin),
):
    if not _role_exists(conn, role):
        raise HTTPException(status_code=404, detail=f"Role '{role}' does not exist.")

    schemas = fetch_all(
        conn,
        f"""
        SELECT nspname AS schema_name,
               has_schema_privilege(%s, nspname, 'USAGE')  AS usage_priv,
               has_schema_privilege(%s, nspname, 'CREATE') AS create_priv
        FROM pg_namespace
        WHERE nspname IN ({_DBA_SCHEMAS_SQL})
        ORDER BY nspname
        """,
        (role, role),
    )
    tables = fetch_all(
        conn,
        f"""
        SELECT n.nspname AS schema_name, c.relname AS object_name,
               has_table_privilege(%s, c.oid, 'SELECT') AS p_select,
               has_table_privilege(%s, c.oid, 'INSERT') AS p_insert,
               has_table_privilege(%s, c.oid, 'UPDATE') AS p_update,
               has_table_privilege(%s, c.oid, 'DELETE') AS p_delete
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname IN ({_DBA_SCHEMAS_SQL}) AND c.relkind IN ('r', 'p', 'v', 'm')
        ORDER BY n.nspname, c.relname
        """,
        (role, role, role, role),
    )
    sequences = fetch_all(
        conn,
        f"""
        SELECT n.nspname AS schema_name, c.relname AS object_name,
               has_sequence_privilege(%s, c.oid, 'USAGE')  AS p_usage,
               has_sequence_privilege(%s, c.oid, 'SELECT') AS p_select,
               has_sequence_privilege(%s, c.oid, 'UPDATE') AS p_update
        FROM pg_class c
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname IN ({_DBA_SCHEMAS_SQL}) AND c.relkind = 'S'
        ORDER BY n.nspname, c.relname
        """,
        (role, role, role),
    )

    def _granted(row: Row, mapping: tuple[tuple[str, str], ...]) -> list[str]:
        return [label for column, label in mapping if row[column]]

    return {
        "role": role,
        "schemas": [
            {
                "schema": r.schema_name,
                "privileges": _granted(r, (("usage_priv", "USAGE"), ("create_priv", "CREATE"))),
            }
            for r in schemas
        ],
        "tables": [
            {
                "schema": r.schema_name,
                "name": r.object_name,
                "privileges": _granted(
                    r, (("p_select", "SELECT"), ("p_insert", "INSERT"), ("p_update", "UPDATE"), ("p_delete", "DELETE"))
                ),
            }
            for r in tables
        ],
        "sequences": [
            {
                "schema": r.schema_name,
                "name": r.object_name,
                "privileges": _granted(r, (("p_usage", "USAGE"), ("p_select", "SELECT"), ("p_update", "UPDATE"))),
            }
            for r in sequences
        ],
    }


@router.post("/db/roles")
def create_db_role(
    body: DbRoleCreateRequest,
    request: Request,
    dry_run: bool = Query(default=False),
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin_csrf),
):
    if _role_exists(conn, body.name):
        raise HTTPException(status_code=409, detail=f"Role '{body.name}' already exists.")

    options = []
    if body.can_login:
        options.append("LOGIN")
    if body.can_create_db:
        options.append("CREATEDB")
    if body.can_create_role:
        options.append("CREATEROLE")
    if body.password:
        options.append("PASSWORD '" + body.password.replace("'", "''") + "'")
    sql = f"CREATE ROLE {_quote_ident(body.name)}" + ((" " + " ".join(options)) if options else "")

    if dry_run:
        return {"ok": True, "dry_run": True, "sql": sql}
    try:
        conn.execute(sql)
    except Exception as exc:
        conn.rollback()
        raise HTTPException(status_code=400, detail=f"PostgreSQL error: {exc}") from exc
    log_audit(
        conn,
        actor_user_id=admin.id,
        actor_role="admin",
        action="ADMIN_DB_CREATED_ROLE",
        target_type="db_role",
        target_id=body.name,
        details={"sql": sql},
        ip_address=request.client.host if request.client else None,
    )
    conn.commit()
    return {"ok": True, "sql": sql}


@router.post("/db/grant")
def grant_db_privileges(
    body: DbPrivilegeRequest,
    request: Request,
    dry_run: bool = Query(default=False),
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin_csrf),
):
    return _apply_privilege_change(conn, body, request, admin, action="GRANT", dry_run=dry_run)


@router.post("/db/revoke")
def revoke_db_privileges(
    body: DbPrivilegeRequest,
    request: Request,
    dry_run: bool = Query(default=False),
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin_csrf),
):
    return _apply_privilege_change(conn, body, request, admin, action="REVOKE", dry_run=dry_run)


LAG_WARN_BYTES = 5 * 1024 * 1024


def _read_standby_snapshot(standby_url: str) -> dict:
    """Best-effort read-only snapshot of the standby node (never raises)."""
    if not standby_url:
        return {"configured": False, "reachable": False}
    snapshot: dict = {"configured": True, "reachable": False}
    standby_conn = None
    try:
        standby_conn = psycopg.connect(
            normalize_dsn(standby_url), row_factory=dict_row, connect_timeout=5
        )
        node = standby_conn.execute(
            """
            SELECT pg_is_in_recovery()                AS in_recovery,
                   current_setting('server_version')  AS version,
                   pg_last_wal_replay_lsn()::text     AS replay_lsn,
                   pg_last_xact_replay_timestamp()    AS replay_ts,
                   pg_is_wal_replay_paused()          AS replay_paused,
                   inet_server_addr()::text           AS server_addr,
                   inet_server_port()                 AS server_port
            """
        ).fetchone()
        receiver = standby_conn.execute(
            """
            SELECT status, sender_host, sender_port, latest_end_lsn::text AS latest_end_lsn
            FROM pg_stat_wal_receiver
            """
        ).fetchone()
        snapshot.update(
            {
                "reachable": True,
                "in_recovery": node["in_recovery"],
                "version": node["version"],
                "server_addr": node["server_addr"],
                "server_port": node["server_port"],
                "replay_lsn": node["replay_lsn"],
                "replay_ts": node["replay_ts"].isoformat() if node["replay_ts"] else None,
                "replay_paused": node["replay_paused"],
                "wal_receiver": dict(receiver) if receiver else None,
            }
        )
    except Exception as exc:
        snapshot["error"] = str(exc)
    finally:
        if standby_conn is not None:
            standby_conn.close()
    return snapshot


@router.get("/db/health")
def db_health(
    conn: psycopg.Connection = Depends(get_db),
    admin: Row = Depends(require_admin),
    settings: Settings = Depends(get_settings),
):
    """Primary/standby roles, streaming replication state, and lag (admin view)."""
    primary = fetch_one(
        conn,
        """
        SELECT pg_is_in_recovery()                AS in_recovery,
               current_setting('server_version')  AS version,
               current_database()                 AS database,
               pg_current_wal_lsn()::text         AS current_lsn,
               inet_server_addr()::text           AS server_addr,
               inet_server_port()                 AS server_port
        """,
    )

    replicas = [
        {
            "application_name": r["application_name"],
            "client_addr": r["client_addr"],
            "state": r["state"],
            "sync_state": r["sync_state"],
            "sent_lsn": r["sent_lsn"],
            "replay_lsn": r["replay_lsn"],
            "replay_lag_bytes": int(r["replay_lag_bytes"]) if r["replay_lag_bytes"] is not None else None,
        }
        for r in fetch_all(
            conn,
            """
            SELECT application_name, client_addr::text AS client_addr, state, sync_state,
                   sent_lsn::text AS sent_lsn, replay_lsn::text AS replay_lsn,
                   pg_wal_lsn_diff(pg_current_wal_lsn(), replay_lsn) AS replay_lag_bytes
            FROM pg_stat_replication
            ORDER BY application_name
            """,
        )
    ]

    streaming = [r for r in replicas if r["state"] == "streaming"]
    lag_values = [r["replay_lag_bytes"] for r in streaming if r["replay_lag_bytes"] is not None]
    lag_bytes = max(lag_values) if lag_values else (0 if streaming else None)

    if primary["in_recovery"]:
        overall = "failover"
    elif not streaming:
        overall = "degraded"
    elif lag_bytes is not None and lag_bytes > LAG_WARN_BYTES:
        overall = "degraded"
    else:
        overall = "healthy"

    standby = _read_standby_snapshot(settings.standby_database_url)
    failover_checks = [
        {"label": "Standby configured and reachable", "ok": bool(standby.get("reachable"))},
        {"label": "Standby is in recovery (promotable)", "ok": bool(standby.get("in_recovery"))},
        {"label": "WAL replay is not paused", "ok": standby.get("replay_paused") is False},
        {"label": "Replication stream is streaming", "ok": bool(streaming)},
        {"label": "Replication lag is zero", "ok": lag_bytes == 0},
    ]

    return {
        "status": overall,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "lag_bytes": lag_bytes,
        "failover": {
            "ready": all(c["ok"] for c in failover_checks),
            "checks": failover_checks,
        },
        "primary": {
            "role": "standby" if primary["in_recovery"] else "primary",
            "in_recovery": primary["in_recovery"],
            "version": primary["version"],
            "database": primary["database"],
            "server_addr": primary["server_addr"],
            "server_port": primary["server_port"],
            "current_lsn": primary["current_lsn"],
            "replicas": replicas,
        },
        "standby": standby,
    }
