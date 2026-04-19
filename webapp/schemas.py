"""Pydantic schemas for request/response bodies.

Kept separate from ORM models so the UI and JSON API can evolve independently. The names
mirror the ORM models for readability.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, EmailStr, Field


class ConnectionIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=255)
    kind: str  # platform | source
    provider: str
    description: str = ""
    config: dict[str, Any] = Field(default_factory=dict)
    secret_refs: dict[str, str] = Field(default_factory=dict)


class ConnectionOut(ConnectionIn):
    id: str
    is_active: bool
    created_at: datetime


class StepIn(BaseModel):
    name: str
    accelerator: str
    spec: dict[str, Any] = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list)
    on_failure: str = "fail"
    retry: int = 0


class PipelineIn(BaseModel):
    name: str = Field(..., min_length=2, max_length=255)
    description: str = ""
    env: str = "dev"
    platform_connection_id: str
    classification: str = "internal"
    notifications: dict[str, Any] = Field(default_factory=dict)
    steps: list[StepIn] = Field(default_factory=list)


class PipelineOut(BaseModel):
    id: str
    name: str
    description: str
    env: str
    platform_connection_id: str
    classification: str
    is_enabled: bool
    created_at: datetime
    updated_at: datetime
    steps: list[StepIn] = Field(default_factory=list)


class ScheduleIn(BaseModel):
    cron: str = Field(..., examples=["0 */4 * * *"])
    timezone: str = "UTC"
    is_enabled: bool = True


class UserIn(BaseModel):
    email: EmailStr
    full_name: str
    password: str = Field(..., min_length=12)
    role: str = "analyst"


class RunOut(BaseModel):
    id: str
    pipeline_id: str
    status: str
    triggered_by: str
    started_at: datetime | None
    finished_at: datetime | None
    duration_ms: int | None
    summary: str
