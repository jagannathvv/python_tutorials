"""DQ rule templates library + visual rule builder fragments."""
from __future__ import annotations

import json
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from accelerators.data_quality.rules import RULE_REGISTRY
from webapp.auth import record_audit, require_role, require_user
from webapp.db import get_db
from webapp.models import RuleTemplate, User
from webapp.routes._common import render

router = APIRouter(prefix="/rules", tags=["rules"])


@router.get("")
def list_view(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    _: Annotated[User, Depends(require_user)],
):
    templates = list(db.scalars(select(RuleTemplate).order_by(RuleTemplate.name)))
    return render(request, "rules/list.html", templates=templates, rule_types=sorted(RULE_REGISTRY))


@router.get("/new")
def new_form(
    request: Request,
    _: Annotated[User, Depends(require_role("admin", "engineer", "steward"))],
):
    return render(
        request, "rules/form.html",
        template=None,
        rule_types=sorted(RULE_REGISTRY),
        rule_descriptions={k: r.description for k, r in RULE_REGISTRY.items()},
    )


@router.post("/save")
async def save(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[User, Depends(require_role("admin", "engineer", "steward"))],
):
    form = await request.form()
    name = form.get("name", "").strip()
    if not name:
        raise HTTPException(400, "Name is required")
    try:
        rules = json.loads(form.get("rules_json", "[]"))
    except json.JSONDecodeError:
        rules = []
    tpl_id = form.get("template_id")
    if tpl_id:
        tpl = db.get(RuleTemplate, tpl_id)
        if tpl is None:
            raise HTTPException(404)
    else:
        tpl = RuleTemplate()
        db.add(tpl)
    tpl.name = name
    tpl.description = form.get("description", "")
    tpl.rules_json = rules
    tpl.tags = [t.strip() for t in form.get("tags", "").split(",") if t.strip()]
    db.commit()
    record_audit(db, user, "rule_template.save", target_type="rule_template", target_id=tpl.id, request=request)
    return RedirectResponse("/rules", status_code=303)


@router.get("/{tid}")
def detail(
    tid: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    _: Annotated[User, Depends(require_user)],
):
    tpl = db.get(RuleTemplate, tid)
    if not tpl:
        raise HTTPException(404)
    return render(request, "rules/form.html", template=tpl, rule_types=sorted(RULE_REGISTRY),
                  rule_descriptions={k: r.description for k, r in RULE_REGISTRY.items()})
