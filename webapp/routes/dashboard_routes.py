"""Landing dashboard - tiles + recent runs."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from webapp.auth import get_current_user, require_user
from webapp.db import get_db
from webapp.models import Connection, Pipeline, PipelineRun, User
from webapp.routes._common import render

router = APIRouter()


@router.get("/")
def index(request: Request, db: Annotated[Session, Depends(get_db)]):
    user = get_current_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    return _dashboard(request, db, user)


@router.get("/dashboard")
def dashboard(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(require_user)],
):
    return _dashboard(request, db, user)


def _dashboard(request: Request, db: Session, user: User):
    counts = {
        "pipelines": db.scalar(select(func.count(Pipeline.id))) or 0,
        "connections": db.scalar(select(func.count(Connection.id))) or 0,
        "runs_today": db.scalar(
            select(func.count(PipelineRun.id)).where(
                func.date(PipelineRun.created_at) == func.date(func.now())
            )
        ) or 0,
    }
    recent = list(db.scalars(select(PipelineRun).order_by(PipelineRun.created_at.desc()).limit(10)))
    pipelines_by_id = {p.id: p for p in db.scalars(select(Pipeline))}
    return render(
        request,
        "dashboard.html",
        counts=counts,
        recent_runs=recent,
        pipelines_by_id=pipelines_by_id,
    )
