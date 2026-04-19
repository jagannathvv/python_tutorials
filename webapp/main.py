"""FastAPI entrypoint - wires routes, templates, static, and lifecycle hooks.

Runs the scheduler in-process by default (``GOVSTUDIO_EMBED_SCHEDULER=1``). In production
deploy the scheduler and worker as separate containers (``orchestration.scheduler:main``,
``orchestration.worker:main``) so the web tier can scale independently.
"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from accelerators.core.logger import configure_logging, get_logger
from webapp.config import get_settings
from webapp.db import init_db

log = get_logger("webapp.main")
settings = get_settings()

BASE_DIR = Path(__file__).parent
TEMPLATES = Jinja2Templates(directory=str(BASE_DIR / "templates"))


@asynccontextmanager
async def _lifespan(app: FastAPI):
    configure_logging("INFO")
    init_db()
    _seed_if_empty()

    scheduler = None
    if os.environ.get("GOVSTUDIO_EMBED_SCHEDULER", "1") == "1":
        from orchestration.scheduler import Scheduler
        scheduler = Scheduler()
        scheduler.start()

    worker_threads = []
    if os.environ.get("GOVSTUDIO_EMBED_WORKER", "1") == "1":
        import threading
        from orchestration.worker import Worker
        for i in range(settings.worker_concurrency):
            w = Worker(worker_id=f"embedded-{i}")
            t = threading.Thread(target=w.run_forever, daemon=True, name=f"govstudio-worker-{i}")
            t.start()
            worker_threads.append((w, t))

    try:
        yield
    finally:
        if scheduler is not None:
            scheduler.stop()
        for w, _ in worker_threads:
            w.stop()


app = FastAPI(
    title=f"{settings.app_name} - Data Engineering Studio",
    version="1.0.0",
    lifespan=_lifespan,
)

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


# Template globals so every page has branding without passing it through every handler.
def _tpl_globals(request: Request, **extra) -> dict:
    from webapp.auth import get_current_user
    from webapp.db import SessionLocal
    db = SessionLocal()
    try:
        token = request.cookies.get(settings.session_cookie)
        user = None
        if token:
            from webapp.auth import load_session_token
            uid = load_session_token(token)
            if uid:
                from webapp.models import User
                user = db.get(User, uid)
        return {
            "request": request,
            "app_name": settings.app_name,
            "agency_name": settings.agency_name,
            "user": user,
            **extra,
        }
    finally:
        db.close()


app.state.tpl_globals = _tpl_globals
app.state.templates = TEMPLATES


# --- Routes ----------------------------------------------------------------
from webapp.routes import (  # noqa: E402
    auth_routes,
    connections_routes,
    dashboard_routes,
    pipelines_routes,
    runs_routes,
    rules_routes,
    users_routes,
)

app.include_router(auth_routes.router)
app.include_router(dashboard_routes.router)
app.include_router(connections_routes.router)
app.include_router(pipelines_routes.router)
app.include_router(runs_routes.router)
app.include_router(rules_routes.router)
app.include_router(users_routes.router)


@app.get("/healthz", response_class=HTMLResponse, include_in_schema=False)
def healthz() -> str:
    return "ok"


def _seed_if_empty() -> None:
    """First run: create an admin user + a demo connection so the UI isn't blank."""
    from sqlalchemy import select

    from webapp.auth import hash_password
    from webapp.db import SessionLocal
    from webapp.models import Connection, RuleTemplate, User
    db = SessionLocal()
    try:
        if db.scalar(select(User).limit(1)):
            return
        db.add(User(
            email="admin@example.gov",
            full_name="Default Administrator",
            password_hash=hash_password("ChangeMeOnFirstLogin!"),
            role="admin",
        ))
        db.add(Connection(
            name="local-demo",
            kind="platform",
            provider="local",
            description="In-memory demo engine. Good for click-through demos, never for production.",
            config_json={},
        ))
        db.add(RuleTemplate(
            name="Common citizen-services rules",
            description="A ready-to-use bundle covering PK, completeness, and referential checks.",
            rules_json=[
                {"type": "primary_key", "columns": ["id"]},
                {"type": "not_null", "column": "created_at"},
                {"type": "accepted_null_ratio", "column": "email", "max_ratio": 0.1, "severity": "warning"},
            ],
            tags=["citizen", "starter"],
        ))
        db.commit()
        log.info("seed.created_admin", email="admin@example.gov")
    finally:
        db.close()
