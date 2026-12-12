"""Authentication routes for Staff and Administrators."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.config import Settings, get_settings
from app.db import get_db
from app.models import StaffUser
from app.schemas import LoginRequest
from app.security import (
    create_session_token,
    get_current_session_payload,
    get_current_user,
    require_csrf,
    verify_password,
)
from app.services.audit import log_audit

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login")
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    stmt = (
        select(StaffUser)
        .options(joinedload(StaffUser.role))
        .where(StaffUser.username == body.username.strip())
    )
    user = db.execute(stmt).scalar_one_or_none()
    client_ip = request.client.host if request.client else None

    if not user or not verify_password(body.password, user.password_hash):
        log_audit(
            db,
            actor_role="anonymous",
            action="LOGIN_FAILED",
            target_type="staff_user",
            target_id=body.username.strip(),
            ip_address=client_ip,
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Maling username o password.",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Hindi aktibo ang account na ito. Makipag-ugnayan sa Administrator.",
        )

    user.last_login_at = datetime.now(timezone.utc)
    token, csrf_token = create_session_token(user.id, user.role.name, settings)

    log_audit(
        db,
        actor_user_id=user.id,
        actor_role=user.role.name,
        action="LOGIN_SUCCESS",
        target_type="staff_user",
        target_id=str(user.id),
        ip_address=client_ip,
    )
    db.commit()

    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        max_age=settings.session_max_age_seconds,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )
    return {
        "user": {
            "id": user.id,
            "username": user.username,
            "full_name": user.full_name,
            "email": user.email,
            "role": user.role.name,
        },
        "csrf_token": csrf_token,
    }


@router.get("/me")
def me(
    request: Request,
    user: StaffUser = Depends(get_current_user),
    payload: dict | None = Depends(get_current_session_payload),
):
    return {
        "user": {
            "id": user.id,
            "username": user.username,
            "full_name": user.full_name,
            "email": user.email,
            "role": user.role.name,
            "is_active": user.is_active,
            "last_login_at": user.last_login_at,
        },
        "csrf_token": (payload or {}).get("csrf", ""),
    }


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    user: StaffUser = Depends(require_csrf),
    settings: Settings = Depends(get_settings),
):
    client_ip = request.client.host if request.client else None
    log_audit(
        db,
        actor_user_id=user.id,
        actor_role=user.role.name,
        action="LOGOUT",
        target_type="staff_user",
        target_id=str(user.id),
        ip_address=client_ip,
    )
    db.commit()
    response.delete_cookie(key=settings.session_cookie_name, path="/")
    return {"ok": True}
