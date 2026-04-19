"""Pipeline list + wizard-style builder.

The builder is intentionally linear: (1) basics, (2) steps, (3) schedule, (4) run.
Every step uses HTMX fragments so there is no full page reload - the target user is at the
10th-grade reading level and benefits from short, focused screens.
"""
from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from accelerators.core.registry import AcceleratorRegistry
from webapp.auth import record_audit, require_role, require_user
from webapp.crud import (
    delete_pipeline,
    enqueue_run,
    get_pipeline,
    list_connections,
    list_pipelines,
    save_pipeline,
    set_schedule,
)
from webapp.db import get_db
from webapp.models import User
from webapp.routes._common import render

router = APIRouter(prefix="/pipelines", tags=["pipelines"])

# Accelerator catalogue presented to the user. "label" and "help" are written in simple
# language so a 10th-grader can choose correctly without a data engineering background.
ACCELERATOR_CATALOG = [
    {"id": "data_ingestion", "label": "Bring in data", "help": "Copy data from a database, file, or API into your warehouse."},
    {"id": "data_profiling", "label": "See what's in the data", "help": "Counts rows, finds missing values, and shows the most common values."},
    {"id": "data_quality", "label": "Check data quality", "help": "Run rules like 'no duplicates' or 'no empty ID column'."},
    {"id": "data_validation", "label": "Check against a contract", "help": "Confirms the columns and types match what you promised downstream teams."},
    {"id": "data_security_pii", "label": "Find personal information", "help": "Scans columns and tags the ones that look like SSN, email, phone, etc."},
    {"id": "data_security_mask", "label": "Hide personal information", "help": "Hides sensitive columns from users who are not on the approved list."},
    {"id": "data_security_rbac", "label": "Set who can see what", "help": "Apply role-based access to your tables."},
    {"id": "data_governance", "label": "Label and document", "help": "Adds owner, description, and classification to a table so it shows in the catalog."},
    {"id": "data_observability", "label": "Watch for problems", "help": "Checks freshness, row counts, and schema drift. Alerts you if something is off."},
    {"id": "data_warehouse_scd", "label": "Build history (SCD)", "help": "Loads a dimension table and keeps a history of changes."},
    {"id": "data_warehouse_dim", "label": "Build a lookup table", "help": "Creates a conformed dimension with a surrogate key."},
    {"id": "data_warehouse_fact", "label": "Build a fact table", "help": "Joins measures to dimensions in a star schema."},
]


@router.get("")
def list_view(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    _: Annotated[User, Depends(require_user)],
):
    return render(request, "pipelines/list.html", pipelines=list_pipelines(db))


@router.get("/new")
def new_form(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    _: Annotated[User, Depends(require_role("admin", "engineer"))],
):
    return render(
        request,
        "pipelines/builder.html",
        pipeline=None,
        platforms=list_connections(db, kind="platform"),
        catalog=ACCELERATOR_CATALOG,
    )


@router.get("/{pid}/edit")
def edit_form(
    pid: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    _: Annotated[User, Depends(require_role("admin", "engineer"))],
):
    p = get_pipeline(db, pid)
    if not p:
        raise HTTPException(404)
    return render(
        request,
        "pipelines/builder.html",
        pipeline=p,
        platforms=list_connections(db, kind="platform"),
        catalog=ACCELERATOR_CATALOG,
    )


@router.get("/{pid}")
def detail(
    pid: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    _: Annotated[User, Depends(require_user)],
):
    p = get_pipeline(db, pid)
    if not p:
        raise HTTPException(404)
    from webapp.crud import list_runs
    return render(
        request,
        "pipelines/detail.html",
        pipeline=p,
        runs=list_runs(db, pipeline_id=pid, limit=20),
        catalog={c["id"]: c for c in ACCELERATOR_CATALOG},
    )


@router.post("/save")
async def save(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(require_role("admin", "engineer"))],
):
    """Accept the full pipeline definition as one POST.

    The builder keeps a JSON blob (``steps_json``) in a hidden field that is updated by tiny
    JS helpers. That lets us ship a rich drag/add UI without a SPA build chain.
    """
    form = await request.form()
    pid = form.get("pipeline_id") or None
    try:
        steps = json.loads(form.get("steps_json", "[]"))
    except json.JSONDecodeError:
        steps = []
    data: dict[str, Any] = {
        "name": form.get("name", "").strip(),
        "description": form.get("description", ""),
        "env": form.get("env", "dev"),
        "platform_connection_id": form.get("platform_connection_id"),
        "classification": form.get("classification", "internal"),
        "notifications": {
            k: form.get(k, "") for k in ("slack_webhook", "teams_webhook", "email_to") if form.get(k)
        },
        "steps": steps,
    }
    if not data["name"] or not data["platform_connection_id"]:
        raise HTTPException(400, "A name and a platform are required to save.")
    pipeline = save_pipeline(db, data, owner_id=user.id, pid=pid)
    record_audit(
        db, user,
        action="pipeline.update" if pid else "pipeline.create",
        target_type="pipeline", target_id=pipeline.id, request=request,
        details={"steps": len(steps)},
    )
    return RedirectResponse(f"/pipelines/{pipeline.id}", status_code=303)


@router.post("/{pid}/run")
def run_now(
    pid: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(require_role("admin", "engineer", "steward"))],
):
    p = get_pipeline(db, pid)
    if not p:
        raise HTTPException(404)
    run = enqueue_run(db, pid, triggered_by="manual", user_id=user.id)
    record_audit(db, user, "run.enqueue", target_type="pipeline", target_id=pid, request=request, details={"run_id": run.id})
    return RedirectResponse(f"/runs/{run.id}", status_code=303)


@router.post("/{pid}/schedule")
async def set_schedule_route(
    pid: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(require_role("admin", "engineer"))],
    cron: Annotated[str, Form()] = "",
    timezone: Annotated[str, Form()] = "UTC",
    enabled: Annotated[str, Form()] = "",
):
    p = get_pipeline(db, pid)
    if not p:
        raise HTTPException(404)
    set_schedule(db, pid, cron=cron, tz=timezone, enabled=(enabled == "on"))
    record_audit(db, user, "schedule.set", target_type="pipeline", target_id=pid, request=request, details={"cron": cron})
    return RedirectResponse(f"/pipelines/{pid}", status_code=303)


@router.post("/{pid}/delete")
def delete(
    pid: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(require_role("admin"))],
):
    delete_pipeline(db, pid)
    record_audit(db, user, "pipeline.delete", target_type="pipeline", target_id=pid, request=request)
    return RedirectResponse("/pipelines", status_code=303)


@router.get("/_accelerators")
def accelerator_list(_: Annotated[User, Depends(require_user)]):
    """JSON of registered accelerators - lets the builder populate dropdowns live."""
    return {"accelerators": AcceleratorRegistry.available(), "catalog": ACCELERATOR_CATALOG}
