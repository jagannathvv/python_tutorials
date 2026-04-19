"""User administration. Admin-only."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from webapp.auth import hash_password, record_audit, require_role
from webapp.crud import create_user, get_user_by_email
from webapp.db import get_db
from webapp.models import User
from webapp.routes._common import render

router = APIRouter(prefix="/users", tags=["users"])


@router.get("")
def list_view(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    _: Annotated[User, Depends(require_role("admin"))],
):
    users = list(db.scalars(select(User).order_by(User.email)))
    return render(request, "users/list.html", users=users)


@router.post("/new")
def create(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[User, Depends(require_role("admin"))],
    email: Annotated[str, Form()],
    full_name: Annotated[str, Form()],
    password: Annotated[str, Form()],
    role: Annotated[str, Form()] = "analyst",
):
    if get_user_by_email(db, email):
        raise HTTPException(400, "A user with that email already exists.")
    if len(password) < 12:
        raise HTTPException(400, "Password must be at least 12 characters.")
    if role not in {"admin", "engineer", "steward", "analyst"}:
        raise HTTPException(400, "Unknown role.")
    user = create_user(db, email=email, full_name=full_name, password_hash=hash_password(password), role=role)
    record_audit(db, admin, "user.create", target_type="user", target_id=user.id, request=request, details={"role": role})
    return RedirectResponse("/users", status_code=303)
