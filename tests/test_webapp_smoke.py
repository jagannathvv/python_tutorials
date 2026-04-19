"""End-to-end smoke test for the web UI.

Spins up the FastAPI app against an ephemeral SQLite DB, exercises the happy paths a
non-technical user would hit in the first session: sign in, see the dashboard, create a
pipeline, view it.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

# Configure env BEFORE any webapp module is imported so lru_cache picks it up.
_TMP = Path(tempfile.mkdtemp())
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP / 'smoke.db'}"
os.environ["GOVSTUDIO_SECRET_KEY"] = "test-key-not-for-prod"
os.environ["GOVSTUDIO_EMBED_SCHEDULER"] = "0"
os.environ["GOVSTUDIO_EMBED_WORKER"] = "0"


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    from webapp.main import app
    with TestClient(app) as c:
        yield c


def test_dashboard_requires_login(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code in (302, 303, 307)
    assert "/login" in r.headers["location"]


def test_login_and_dashboard(client):
    r = client.post(
        "/login",
        data={"email": "admin@example.gov", "password": "ChangeMeOnFirstLogin!"},
        follow_redirects=False,
    )
    assert r.status_code in (302, 303), r.text
    r = client.get("/dashboard")
    assert r.status_code == 200
    assert "Hi," in r.text
    assert "Recent runs" in r.text


def test_create_pipeline_and_run(client):
    client.post(
        "/login",
        data={"email": "admin@example.gov", "password": "ChangeMeOnFirstLogin!"},
    )

    from sqlalchemy import select

    from webapp.db import SessionLocal
    from webapp.models import Connection
    with SessionLocal() as db:
        conn = db.scalar(select(Connection).where(Connection.name == "local-demo"))
        assert conn is not None
        platform_id = conn.id

    r = client.post(
        "/pipelines/save",
        data={
            "name": "smoke-pipeline",
            "description": "made by test",
            "env": "dev",
            "classification": "internal",
            "platform_connection_id": platform_id,
            "steps_json": "[]",
        },
        follow_redirects=False,
    )
    assert r.status_code == 303, r.text
    pid = r.headers["location"].rsplit("/", 1)[-1]

    r = client.get(f"/pipelines/{pid}")
    assert r.status_code == 200
    assert "smoke-pipeline" in r.text


def test_connections_page_lists_providers(client):
    client.post(
        "/login",
        data={"email": "admin@example.gov", "password": "ChangeMeOnFirstLogin!"},
    )
    r = client.get("/connections/new")
    assert r.status_code == 200
    assert "Databricks" in r.text
    assert "Snowflake" in r.text
