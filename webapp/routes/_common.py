"""Shared route helpers - the Jinja environment and a current-user dependency."""
from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.responses import HTMLResponse


def render(request: Request, template: str, **context: Any) -> HTMLResponse:
    tpl = request.app.state.templates
    globals_fn = request.app.state.tpl_globals
    ctx = globals_fn(request, **context)
    # Starlette 1.x: TemplateResponse(request, name, context). Older signatures took
    # (name, context). We target the modern API.
    try:
        return tpl.TemplateResponse(request, template, ctx)
    except TypeError:
        return tpl.TemplateResponse(template, ctx)


def is_htmx(request: Request) -> bool:
    return request.headers.get("hx-request", "").lower() == "true"
