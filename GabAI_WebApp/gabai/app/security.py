"""Authentication, password hashing, CSRF protection, and RBAC dependencies."""

import secrets
from typing import Optional

import bcrypt
import psycopg
from fastapi import Cookie, Depends, Header, HTTPException, Request, status
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.config import Settings, get_settings
from app.db import Row, fetch_one, get_db


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using bcrypt."""
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(plain_password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    if not plain_password or not password_hash:
        return False
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def _get_serializer(settings: Settings) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.secret_key, salt="gabai-auth-session-v1")


def create_session_token(user_id: int, role_name: str, settings: Settings) -> tuple[str, str]:
    """Create a signed session token and associated CSRF token."""
    csrf_token = secrets.token_urlsafe(24)
    payload = {"uid": user_id, "role": role_name, "csrf": csrf_token}
    token = _get_serializer(settings).dumps(payload)
    return token, csrf_token


def decode_session_token(token: str, settings: Settings) -> Optional[dict]:
    """Verify and decode a signed session token."""
    if not token:
        return None
    try:
        return _get_serializer(settings).loads(token, max_age=settings.session_max_age_seconds)
    except (BadSignature, SignatureExpired):
        return None


def get_current_session_payload(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> Optional[dict]:
    cookie_val = request.cookies.get(settings.session_cookie_name)
    if not cookie_val:
        return None
    return decode_session_token(cookie_val, settings)


def get_current_user(
    request: Request,
    conn: psycopg.Connection = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Row:
    """Authenticate the current staff/admin user from the HttpOnly session cookie."""
    cookie_val = request.cookies.get(settings.session_cookie_name)
    payload = decode_session_token(cookie_val or "", settings)
    if not payload or "uid" not in payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Kinakailangan mag-login upang magpatuloy.",
        )

    user = fetch_one(
        conn,
        """
        SELECT u.id, u.username, u.full_name, u.email, u.password_hash,
               u.role_id, u.is_active, u.last_login_at, r.name AS role_name
        FROM staff_users u
        JOIN roles r ON r.id = u.role_id
        WHERE u.id = %s
        """,
        (payload["uid"],),
    )
    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Hindi aktibo o hindi wasto ang account.",
        )
    user.role = Row({"id": user.role_id, "name": user.role_name})
    request.state.session_payload = payload
    return user


def require_csrf(
    request: Request,
    x_csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
    user: Row = Depends(get_current_user),
) -> Row:
    """Enforce CSRF token validation for authenticated state-changing requests."""
    payload = getattr(request.state, "session_payload", None) or {}
    expected = payload.get("csrf", "")
    if not expected or not x_csrf_token or not secrets.compare_digest(expected, x_csrf_token):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Hindi wastong security token (CSRF). Pakisubukan muling mag-login.",
        )
    return user


def require_staff(user: Row = Depends(get_current_user)) -> Row:
    """Allow both staff and admin roles."""
    if user.role.name not in ("staff", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Walang pahintulot para sa pahinang ito.",
        )
    return user


def require_admin(user: Row = Depends(get_current_user)) -> Row:
    """Allow only admin role."""
    if user.role.name != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Para sa Administrator lamang ang seksyong ito.",
        )
    return user


def require_staff_csrf(user: Row = Depends(require_csrf)) -> Row:
    """Authenticated staff or admin with valid CSRF token."""
    if user.role.name not in ("staff", "admin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Walang pahintulot.")
    return user


def require_admin_csrf(user: Row = Depends(require_csrf)) -> Row:
    """Authenticated admin with valid CSRF token."""
    if user.role.name != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Para sa Administrator lamang ang aksyong ito.",
        )
    return user
