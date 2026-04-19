"""Sign in / sign out. Deliberately minimal; front with OIDC in production."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from webapp.auth import authenticate_user, make_session_token, record_audit, session_cookie_kwargs
from webapp.db import get_db
from webapp.routes._common import render

router = APIRouter(tags=["auth"])


@router.get("/login")
def login_form(request: Request):
    return render(request, "auth/login.html", error=None)


@router.post("/login")
def login(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    email: Annotated[str, Form()],
    password: Annotated[str, Form()],
):
    user = authenticate_user(db, email, password)
    if not user:
        record_audit(db, None, "login.failed", target_type="user", details={"email": email}, request=request)
        return render(request, "auth/login.html", error="Email or password didn't match. Please try again.")
    token = make_session_token(user.id)
    record_audit(db, user, "login.success", request=request)
    resp = RedirectResponse("/", status_code=303)
    resp.set_cookie(value=token, **session_cookie_kwargs())
    return resp


@router.get("/logout")
def logout(request: Request, db: Annotated[Session, Depends(get_db)]):
    from webapp.auth import get_current_user
    user = get_current_user(request, db)
    if user:
        record_audit(db, user, "logout", request=request)
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie("govstudio_session", path="/")
    return resp
