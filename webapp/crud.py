"""Database helpers.

Thin wrappers so routes stay focused on HTTP concerns and business logic (validation, audit,
enqueue) has one home. Everything here takes a Session and returns ORM objects.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from webapp.models import (
    Connection,
    Pipeline,
    PipelineRun,
    PipelineStep,
    Schedule,
    StepRun,
    User,
    WorkItem,
)


# ---- Connections -----------------------------------------------------------
def list_connections(db: Session, kind: str | None = None) -> list[Connection]:
    stmt = select(Connection).order_by(Connection.name)
    if kind:
        stmt = stmt.where(Connection.kind == kind)
    return list(db.scalars(stmt))


def get_connection(db: Session, cid: str) -> Connection | None:
    return db.get(Connection, cid)


def create_connection(db: Session, data: dict[str, Any], created_by: str | None) -> Connection:
    conn = Connection(
        name=data["name"],
        kind=data["kind"],
        provider=data["provider"],
        description=data.get("description", ""),
        config_json=data.get("config", {}),
        secret_refs_json=data.get("secret_refs", {}),
        created_by_id=created_by,
    )
    db.add(conn)
    db.commit()
    db.refresh(conn)
    return conn


def update_connection(db: Session, cid: str, data: dict[str, Any]) -> Connection | None:
    conn = db.get(Connection, cid)
    if not conn:
        return None
    for k in ("name", "description", "config_json", "secret_refs_json", "is_active"):
        src_key = {"config_json": "config", "secret_refs_json": "secret_refs"}.get(k, k)
        if src_key in data:
            setattr(conn, k, data[src_key])
    db.commit()
    db.refresh(conn)
    return conn


# ---- Pipelines -------------------------------------------------------------
def list_pipelines(db: Session) -> list[Pipeline]:
    return list(db.scalars(select(Pipeline).order_by(Pipeline.updated_at.desc())))


def get_pipeline(db: Session, pid: str) -> Pipeline | None:
    return db.get(Pipeline, pid)


def save_pipeline(db: Session, data: dict[str, Any], owner_id: str | None, pid: str | None = None) -> Pipeline:
    if pid:
        pipeline = db.get(Pipeline, pid)
        if pipeline is None:
            raise KeyError(f"pipeline {pid} not found")
        # Wipe and recreate steps - simpler than diffing, and UI always POSTs the full list.
        for s in list(pipeline.steps):
            db.delete(s)
        db.flush()
    else:
        pipeline = Pipeline(owner_id=owner_id)
        db.add(pipeline)

    pipeline.name = data["name"]
    pipeline.description = data.get("description", "")
    pipeline.env = data.get("env", "dev")
    pipeline.platform_connection_id = data["platform_connection_id"]
    pipeline.classification = data.get("classification", "internal")
    pipeline.notifications_json = data.get("notifications", {})

    for idx, step in enumerate(data.get("steps", [])):
        pipeline.steps.append(PipelineStep(
            position=idx,
            name=step["name"],
            accelerator=step["accelerator"],
            spec_json=step.get("spec", {}),
            depends_on_json=step.get("depends_on", []),
            on_failure=step.get("on_failure", "fail"),
            retry=int(step.get("retry", 0)),
            timeout_seconds=step.get("timeout_seconds"),
        ))

    db.commit()
    db.refresh(pipeline)
    return pipeline


def delete_pipeline(db: Session, pid: str) -> bool:
    p = db.get(Pipeline, pid)
    if not p:
        return False
    db.delete(p)
    db.commit()
    return True


# ---- Schedules -------------------------------------------------------------
def set_schedule(db: Session, pipeline_id: str, cron: str, tz: str = "UTC", enabled: bool = True) -> Schedule:
    sched = db.scalar(select(Schedule).where(Schedule.pipeline_id == pipeline_id))
    if not sched:
        sched = Schedule(pipeline_id=pipeline_id)
        db.add(sched)
    sched.cron = cron
    sched.timezone = tz
    sched.is_enabled = enabled
    db.commit()
    db.refresh(sched)
    return sched


def list_active_schedules(db: Session) -> list[Schedule]:
    return list(db.scalars(
        select(Schedule).join(Pipeline).where(
            Schedule.is_enabled.is_(True), Pipeline.is_enabled.is_(True)
        )
    ))


# ---- Runs ------------------------------------------------------------------
def enqueue_run(db: Session, pipeline_id: str, triggered_by: str, user_id: str | None = None) -> PipelineRun:
    run = PipelineRun(
        pipeline_id=pipeline_id,
        status="queued",
        triggered_by=triggered_by,
        triggered_by_user_id=user_id,
        correlation_id=str(uuid.uuid4()),
    )
    db.add(run)
    db.flush()
    db.add(WorkItem(run_id=run.id))
    db.commit()
    db.refresh(run)
    return run


def list_runs(db: Session, pipeline_id: str | None = None, limit: int = 50) -> list[PipelineRun]:
    stmt = select(PipelineRun).order_by(desc(PipelineRun.created_at)).limit(limit)
    if pipeline_id:
        stmt = stmt.where(PipelineRun.pipeline_id == pipeline_id)
    return list(db.scalars(stmt))


def get_run(db: Session, run_id: str) -> PipelineRun | None:
    return db.get(PipelineRun, run_id)


def get_step_runs(db: Session, run_id: str) -> list[StepRun]:
    return list(db.scalars(
        select(StepRun).where(StepRun.pipeline_run_id == run_id).order_by(StepRun.started_at.nulls_last())
    ))


def mark_run(db: Session, run: PipelineRun, *, status: str, summary: str = "", report: dict | None = None) -> None:
    run.status = status
    now = datetime.now(timezone.utc)
    if status == "running" and run.started_at is None:
        run.started_at = now
    if status in {"success", "failure", "warning", "canceled"}:
        run.finished_at = now
        if run.started_at:
            run.duration_ms = int((run.finished_at - run.started_at).total_seconds() * 1000)
    if summary:
        run.summary = summary
    if report is not None:
        run.report_json = report
    db.commit()


# ---- Work queue ------------------------------------------------------------
def claim_work(db: Session, worker_id: str) -> WorkItem | None:
    """Atomically pick one ready WorkItem. Uses FOR UPDATE SKIP LOCKED on Postgres."""
    stmt = (
        select(WorkItem)
        .where(WorkItem.status == "ready")
        .order_by(WorkItem.priority.asc(), WorkItem.available_at.asc())
        .limit(1)
    )
    dialect = db.bind.dialect.name if db.bind else ""
    if dialect == "postgresql":
        stmt = stmt.with_for_update(skip_locked=True)
    item = db.scalar(stmt)
    if item is None:
        return None
    item.status = "claimed"
    item.claimed_by = worker_id
    item.claimed_at = datetime.now(timezone.utc)
    item.attempts += 1
    db.commit()
    db.refresh(item)
    return item


def complete_work(db: Session, item: WorkItem, success: bool, error: str = "") -> None:
    item.status = "done" if success else "failed"
    item.last_error = error
    db.commit()


# ---- Users -----------------------------------------------------------------
def get_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.lower()))


def create_user(db: Session, *, email: str, full_name: str, password_hash: str, role: str = "analyst") -> User:
    user = User(
        email=email.lower(),
        full_name=full_name,
        password_hash=password_hash,
        role=role,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user
