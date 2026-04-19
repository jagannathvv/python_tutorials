"""Minimal, deliberately boring auth.

Argon2id password hashing + itsdangerous signed cookies. Good enough to demo and stand up in
a gov tenant; the expectation is to front this with OIDC (Okta / Entra ID) once deployed - the
``authenticate_user`` function is the single seam to replace.
"""
from __future__ import annotations

from datetime import timedelta
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Cookie, Depends, HTTPException, Request, status
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy import select
from sqlalchemy.orm import Session

from webapp.config import get_settings
from webapp.db import get_db
from webapp.models import AuditEvent, User

_hasher = PasswordHasher()
_settings = get_settings()
_serializer = URLSafeTimedSerializer(_settings.secret_key, salt="govstudio.session")


def hash_password(raw: str) -> str:
    return _hasher.hash(raw)


def verify_password(raw: str, hashed: str) -> bool:
    try:
        _hasher.verify(hashed, raw)
        return True
    except VerifyMismatchError:
        return False


def make_session_token(user_id: str) -> str:
    return _serializer.dumps({"uid": user_id})


def load_session_token(token: str) -> str | None:
    try:
        data = _serializer.loads(token, max_age=_settings.session_hours * 3600)
    except (BadSignature, SignatureExpired):
        return None
    return data.get("uid")


def authenticate_user(db: Session, email: str, password: str) -> User | None:
    user = db.scalar(select(User).where(User.email == email.lower()))
    if not user or not user.is_active:
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


def get_current_user(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    session: Annotated[str | None, Cookie(alias=_settings.session_cookie)] = None,
) -> User | None:
    if not session:
        return None
    uid = load_session_token(session)
    if not uid:
        return None
    return db.get(User, uid)


def require_user(user: Annotated[User | None, Depends(get_current_user)]) -> User:
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Sign in required")
    return user


def require_role(*roles: str):
    def _dep(user: Annotated[User, Depends(require_user)]) -> User:
        if user.role not in roles and user.role != "admin":
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Not enough permissions")
        return user
    return _dep


def record_audit(
    db: Session,
    user: User | None,
    action: str,
    target_type: str = "",
    target_id: str = "",
    details: dict | None = None,
    request: Request | None = None,
) -> None:
    evt = AuditEvent(
        actor_user_id=user.id if user else None,
        actor_email=user.email if user else "",
        action=action,
        target_type=target_type,
        target_id=target_id,
        details_json=details or {},
        ip_address=(request.client.host if request and request.client else ""),
        user_agent=(request.headers.get("user-agent", "") if request else ""),
    )
    db.add(evt)
    db.commit()


def session_cookie_kwargs(expires: int | None = None) -> dict:
    return {
        "key": _settings.session_cookie,
        "httponly": True,
        "samesite": "lax",
        "secure": False,  # set True behind HTTPS in production
        "max_age": expires if expires is not None else _settings.session_hours * 3600,
        "path": "/",
    }


__all__ = [
    "authenticate_user",
    "get_current_user",
    "hash_password",
    "make_session_token",
    "record_audit",
    "require_role",
    "require_user",
    "session_cookie_kwargs",
    "timedelta",
]
