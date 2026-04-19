"""SQLAlchemy ORM models.

The schema is deliberately normalised around four concepts an analyst already understands:

    Connection  (how do I reach the data?)
    Pipeline    (what do I want to run?)
    Step        (one block in the pipeline)
    Run         (what happened when I pressed Go?)

Plus: users, audit log, DQ rule templates, data contracts, schedules, secret references.
Every JSON-ish field is stored in a JSON column so the schema doesn't need to change when a
new accelerator is added - important for long-lived gov systems on an ATO change-freeze.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from webapp.db import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# --- Users & auth ------------------------------------------------------------
class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    # One of: admin | engineer | steward | analyst (maps to platform roles).
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="analyst")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# --- Connections (platforms + data sources) ---------------------------------
class Connection(Base):
    """A place we can read from or write to.

    ``kind = 'platform'`` means a compute platform (Databricks / Snowflake).
    ``kind = 'source'``   means an inbound source (JDBC, API, object storage, Kafka).
    """

    __tablename__ = "connections"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)         # platform | source
    provider: Mapped[str] = mapped_column(String(64), nullable=False)     # databricks|snowflake|postgres|s3|api|kafka
    description: Mapped[str] = mapped_column(Text, default="")
    # Non-secret connection params (host, account, region, etc.)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # References to secrets stored externally (scope/key only). Never store raw secrets here.
    secret_refs_json: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    created_by_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)


# --- Pipelines --------------------------------------------------------------
class Pipeline(Base):
    __tablename__ = "pipelines"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    # Environment slug: dev | test | stg | prod
    env: Mapped[str] = mapped_column(String(16), nullable=False, default="dev")
    platform_connection_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("connections.id"), nullable=False
    )
    # Owner is a user_id; pipeline is visible to all authenticated users but only editable by owner+admin.
    owner_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    # Classification drives the default retention and review cadence.
    classification: Mapped[str] = mapped_column(String(32), default="internal")  # public | internal | sensitive | restricted
    # Enabled pipelines are visible on the scheduler; disabled are paused but preserved.
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Slack / Teams webhooks, notification preferences, etc.
    notifications_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    platform: Mapped[Connection] = relationship("Connection")
    steps: Mapped[list["PipelineStep"]] = relationship(
        "PipelineStep", back_populates="pipeline", cascade="all, delete-orphan",
        order_by="PipelineStep.position",
    )
    schedules: Mapped[list["Schedule"]] = relationship(
        "Schedule", back_populates="pipeline", cascade="all, delete-orphan"
    )


class PipelineStep(Base):
    __tablename__ = "pipeline_steps"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    pipeline_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("pipelines.id", ondelete="CASCADE"), nullable=False, index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    accelerator: Mapped[str] = mapped_column(String(64), nullable=False)
    # Full spec the accelerator understands.
    spec_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # Step names (within the same pipeline) this step depends on.
    depends_on_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    on_failure: Mapped[str] = mapped_column(String(16), default="fail")  # fail | continue | warn
    retry: Mapped[int] = mapped_column(Integer, default=0)
    timeout_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    pipeline: Mapped[Pipeline] = relationship("Pipeline", back_populates="steps")

    __table_args__ = (UniqueConstraint("pipeline_id", "name", name="uq_step_name_per_pipeline"),)


class Schedule(Base):
    __tablename__ = "schedules"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    pipeline_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("pipelines.id", ondelete="CASCADE"), nullable=False, index=True
    )
    cron: Mapped[str] = mapped_column(String(64), nullable=False)     # e.g. "0 */4 * * *"
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    next_fire_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_fire_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    pipeline: Mapped[Pipeline] = relationship("Pipeline", back_populates="schedules")


# --- Runs -------------------------------------------------------------------
class PipelineRun(Base):
    __tablename__ = "pipeline_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    pipeline_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("pipelines.id"), nullable=False, index=True
    )
    # queued -> running -> success | failure | warning | canceled
    status: Mapped[str] = mapped_column(String(16), default="queued", nullable=False, index=True)
    triggered_by: Mapped[str] = mapped_column(String(32), default="manual")   # manual | schedule | api
    triggered_by_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    correlation_id: Mapped[str] = mapped_column(String(64), default=_uuid, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Human-readable summary shown on the dashboard.
    summary: Mapped[str] = mapped_column(Text, default="")
    # Full structured run report (studio.orchestrator.PipelineRun.as_dict()).
    report_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class StepRun(Base):
    __tablename__ = "step_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    pipeline_run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("pipeline_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    step_name: Mapped[str] = mapped_column(String(255), nullable=False)
    accelerator: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    issues_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    logs_text: Mapped[str] = mapped_column(Text, default="")


# --- Reusable artifacts -----------------------------------------------------
class RuleTemplate(Base):
    """Reusable DQ rule bundles. Users pick a template and customise."""
    __tablename__ = "rule_templates"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    # The spec body (same shape as data_quality accelerator spec).
    rules_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class DataContract(Base):
    """Stored schema contracts for the data_validation accelerator."""
    __tablename__ = "data_contracts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    table_fqn: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    owner: Mapped[str] = mapped_column(String(255), default="")
    classification: Mapped[str] = mapped_column(String(32), default="internal")
    # Same shape as the contract: {columns, primary_key, foreign_keys, row_count_min, ...}
    contract_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class SecretRef(Base):
    """Pointer to a secret in an external vault (Key Vault / Secrets Manager / Databricks Secrets).

    The DB only holds the pointer. The value is resolved at runtime, never logged.
    """
    __tablename__ = "secret_refs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    alias: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    # e.g. "aws_sm:prod/benefits_db/password" or "dbx:prod-scope/jdbc_pw"
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    path: Mapped[str] = mapped_column(String(512), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")


# --- Queue (work items) -----------------------------------------------------
class WorkItem(Base):
    """Atomic unit of work picked up by the worker loop.

    Simple Postgres-friendly queue: one row per scheduled run. Worker claims with
    ``SELECT ... FOR UPDATE SKIP LOCKED`` so multiple workers scale horizontally.
    """
    __tablename__ = "work_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(String(36), ForeignKey("pipeline_runs.id"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), default="ready", nullable=False, index=True)  # ready|claimed|done|failed
    priority: Mapped[int] = mapped_column(Integer, default=100)
    claimed_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    last_error: Mapped[str] = mapped_column(Text, default="")


# --- Audit log (NIST AU-2, AU-3) --------------------------------------------
class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    actor_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    actor_email: Mapped[str] = mapped_column(String(255), default="")
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)  # pipeline.create, run.start, ...
    target_type: Mapped[str] = mapped_column(String(32), default="")
    target_id: Mapped[str] = mapped_column(String(64), default="")
    ip_address: Mapped[str] = mapped_column(String(64), default="")
    user_agent: Mapped[str] = mapped_column(String(255), default="")
    # Whatever else matters for the event (before/after, diff, reason, ...)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
