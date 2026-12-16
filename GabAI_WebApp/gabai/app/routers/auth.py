"""Authentication routes for Staff and Administrators."""

from datetime import datetime, timedelta, timezone

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.config import Settings, get_settings
from app.db import Row, fetch_one, fetch_scalar, get_db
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

LOGIN_SUCCESS_DEDUP_SECONDS = 120


def _as_utc(value: datetime) -> datetime:
    """Normalise a stored timestamp to timezone-aware UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _is_duplicate_login(conn: psycopg.Connection, user_id: int) -> bool:
    """Return True when a fresh LOGIN_SUCCESS row should be suppressed as noise.

    The account already has a LOGIN_SUCCESS with no intervening LOGOUT inside the
    dedup window, so this is a repeat of the same sign-in rather than a new one.
    """
    since = datetime.now(timezone.utc) - timedelta(seconds=LOGIN_SUCCESS_DEDUP_SECONDS)
    last_login = fetch_scalar(
        conn,
        """
        SELECT occurred_at FROM audit_log
        WHERE metadata->>'app_actor_user_id' = %s AND action = 'LOGIN_SUCCESS'
        ORDER BY occurred_at DESC LIMIT 1
        """,
        (str(user_id),),
    )
    if last_login is None or _as_utc(last_login) < since:
        return False
    last_logout = fetch_scalar(
        conn,
        """
        SELECT occurred_at FROM audit_log
        WHERE metadata->>'app_actor_user_id' = %s AND action = 'LOGOUT'
        ORDER BY occurred_at DESC LIMIT 1
        """,
        (str(user_id),),
    )
    return not (last_logout is not None and _as_utc(last_logout) > _as_utc(last_login))


@router.post("/login")
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    conn: psycopg.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    user = fetch_one(
        conn,
        """
        SELECT u.id, u.username, u.full_name, u.email, u.password_hash,
               u.is_active, r.name AS role_name
        FROM staff_users u
        JOIN roles r ON r.id = u.role_id
        WHERE u.username = %s
        """,
        (body.username.strip(),),
    )
    client_ip = request.client.host if request.client else None

    if not user or not verify_password(body.password, user.password_hash):
        log_audit(
            conn,
            actor_role="anonymous",
            action="LOGIN_FAILED",
            target_type="staff_account",
            target_id=body.username.strip(),
            details={"reason": "invalid_credentials", "channel": "portal"},
            ip_address=client_ip,
        )
        conn.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Maling username o password.",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Hindi aktibo ang account na ito. Makipag-ugnayan sa Administrator.",
        )

    now = datetime.now(timezone.utc)
    conn.execute(
        "UPDATE staff_users SET last_login_at = %s, updated_at = now() WHERE id = %s",
        (now, user.id),
    )
    token, csrf_token = create_session_token(user.id, user.role_name, settings)

    if not _is_duplicate_login(conn, user.id):
        log_audit(
            conn,
            actor_user_id=user.id,
            actor_role=user.role_name,
            action="LOGIN_SUCCESS",
            target_type="staff_account",
            target_id=str(user.id),
            details={"role": user.role_name, "channel": "portal"},
            ip_address=client_ip,
        )
    conn.commit()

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
            "role": user.role_name,
        },
        "csrf_token": csrf_token,
    }


@router.get("/me")
def me(
    request: Request,
    user: Row = Depends(get_current_user),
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
    conn: psycopg.Connection = Depends(get_db),
    user: Row = Depends(require_csrf),
    settings: Settings = Depends(get_settings),
):
    client_ip = request.client.host if request.client else None
    log_audit(
        conn,
        actor_user_id=user.id,
        actor_role=user.role.name,
        action="LOGOUT",
        target_type="staff_account",
        target_id=str(user.id),
        details={"role": user.role.name, "channel": "portal"},
        ip_address=client_ip,
    )
    conn.commit()
    response.delete_cookie(key=settings.session_cookie_name, path="/")
    return {"ok": True}
