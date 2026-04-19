"""Runtime configuration read from environment variables.

Deliberately simple: one class, pydantic-backed. Fits the 12-factor app pattern so the same
artifact runs on a laptop (SQLite) and on AWS GovCloud / Azure Gov (Postgres over TLS).
"""
from __future__ import annotations

import os
from functools import lru_cache

from pydantic import BaseModel


class Settings(BaseModel):
    # Database. Default is local SQLite so a fresh clone "just runs".
    database_url: str = os.environ.get("DATABASE_URL", "sqlite:///./govstudio.db")
    # Session / cookie signing.
    secret_key: str = os.environ.get("GOVSTUDIO_SECRET_KEY", "change-me-before-prod-deploy")
    session_cookie: str = "govstudio_session"
    session_hours: int = 8
    # Worker / scheduler.
    worker_poll_seconds: int = int(os.environ.get("WORKER_POLL_SECONDS", "5"))
    worker_concurrency: int = int(os.environ.get("WORKER_CONCURRENCY", "2"))
    # Feature flags.
    allow_public_signup: bool = os.environ.get("ALLOW_PUBLIC_SIGNUP", "false").lower() == "true"
    # Branding - agencies often want their own name on the screen.
    app_name: str = os.environ.get("APP_NAME", "GovStudio")
    agency_name: str = os.environ.get("AGENCY_NAME", "Public Sector")


@lru_cache
def get_settings() -> Settings:
    return Settings()
