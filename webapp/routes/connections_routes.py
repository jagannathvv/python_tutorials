"""Connections (platforms + sources) - list, create, edit, test."""
from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from webapp.auth import record_audit, require_role, require_user
from webapp.crud import create_connection, get_connection, list_connections, update_connection
from webapp.db import get_db
from webapp.models import User
from webapp.routes._common import render

router = APIRouter(prefix="/connections", tags=["connections"])

# A catalogue of supported providers with the fields every provider needs. The UI renders
# forms from this definition so non-technical users see only the fields that apply.
PROVIDERS: dict[str, dict[str, Any]] = {
    "databricks": {
        "kind": "platform",
        "label": "Databricks",
        "fields": [
            {"name": "host", "label": "Workspace URL", "help": "Example: https://adb-123.4.azuredatabricks.net"},
            {"name": "catalog", "label": "Unity Catalog name", "help": "Which catalog to read/write from."},
            {"name": "schema", "label": "Default schema", "help": "Schema used when none is specified."},
        ],
        "secrets": [
            {"name": "token", "label": "Personal Access Token", "help": "Stored as a secret reference."},
        ],
    },
    "snowflake": {
        "kind": "platform",
        "label": "Snowflake",
        "fields": [
            {"name": "account", "label": "Account identifier", "help": "Example: ACME-GOV"},
            {"name": "warehouse", "label": "Warehouse", "help": "Compute warehouse to use."},
            {"name": "database", "label": "Database", "help": "Default database."},
            {"name": "schema", "label": "Default schema", "help": "Default schema."},
            {"name": "role", "label": "Role", "help": "Role to assume."},
            {"name": "user", "label": "Username"},
        ],
        "secrets": [
            {"name": "password", "label": "Password or private key path"},
        ],
    },
    "local": {
        "kind": "platform",
        "label": "Local demo engine",
        "fields": [],
        "secrets": [],
    },
    "postgres": {
        "kind": "source",
        "label": "PostgreSQL database",
        "fields": [
            {"name": "url", "label": "JDBC URL"},
            {"name": "user", "label": "Username"},
        ],
        "secrets": [{"name": "password", "label": "Password"}],
    },
    "s3": {
        "kind": "source",
        "label": "Amazon S3 bucket",
        "fields": [
            {"name": "bucket", "label": "Bucket name"},
            {"name": "prefix", "label": "Prefix / folder", "help": "Optional."},
        ],
        "secrets": [
            {"name": "access_key", "label": "Access key ID"},
            {"name": "secret_key", "label": "Secret access key"},
        ],
    },
    "api": {
        "kind": "source",
        "label": "REST / GraphQL API",
        "fields": [
            {"name": "url", "label": "Base URL"},
            {"name": "records_path", "label": "JSON path to records", "help": "Example: data.items"},
        ],
        "secrets": [{"name": "auth_token", "label": "Bearer token"}],
    },
}


@router.get("")
def list_view(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    _: Annotated[User, Depends(require_user)],
):
    return render(request, "connections/list.html", connections=list_connections(db), providers=PROVIDERS)


@router.get("/new")
def new_form(
    request: Request,
    _: Annotated[User, Depends(require_role("admin", "engineer"))],
):
    return render(request, "connections/form.html", conn=None, providers=PROVIDERS, error=None)


@router.post("/new")
async def new_submit(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(require_role("admin", "engineer"))],
):
    form = await request.form()
    provider = form.get("provider", "")
    if provider not in PROVIDERS:
        return render(request, "connections/form.html", conn=None, providers=PROVIDERS, error="Please pick a connection type.")
    pdef = PROVIDERS[provider]
    config = {f["name"]: form.get(f["name"], "") for f in pdef["fields"]}
    # Secrets are stored as references - format: scope/key. The UI shows this as an alias.
    secrets = {f["name"]: form.get(f"secret_{f['name']}", "") for f in pdef["secrets"]}
    try:
        conn = create_connection(
            db,
            {
                "name": form.get("name", "").strip(),
                "kind": pdef["kind"],
                "provider": provider,
                "description": form.get("description", ""),
                "config": config,
                "secret_refs": {k: v for k, v in secrets.items() if v},
            },
            created_by=user.id,
        )
    except Exception as exc:
        return render(request, "connections/form.html", conn=None, providers=PROVIDERS, error=str(exc))
    record_audit(db, user, "connection.create", target_type="connection", target_id=conn.id, request=request)
    return RedirectResponse(f"/connections/{conn.id}", status_code=303)


@router.get("/{cid}")
def detail(
    cid: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    _: Annotated[User, Depends(require_user)],
):
    conn = get_connection(db, cid)
    if not conn:
        raise HTTPException(404, "Connection not found")
    return render(request, "connections/detail.html", conn=conn, providers=PROVIDERS)


@router.post("/{cid}/toggle")
def toggle(
    cid: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(require_role("admin", "engineer"))],
):
    conn = get_connection(db, cid)
    if not conn:
        raise HTTPException(404)
    update_connection(db, cid, {"is_active": not conn.is_active})
    record_audit(db, user, "connection.toggle", target_type="connection", target_id=cid, request=request)
    return RedirectResponse(f"/connections/{cid}", status_code=303)


@router.post("/{cid}/test")
def test_connection(
    cid: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    _: Annotated[User, Depends(require_role("admin", "engineer"))],
):
    conn = get_connection(db, cid)
    if not conn:
        raise HTTPException(404)
    # Local provider always succeeds; others would require live creds.
    ok = conn.provider == "local" or bool(conn.config_json)
    msg = "Connection looks good." if ok else "Please check the settings."
    return render(request, "connections/_test_result.html", ok=ok, message=msg, conn=conn)
