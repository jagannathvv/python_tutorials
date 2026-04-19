"""Pipeline runs - history, detail, and live streaming via Server-Sent Events."""
from __future__ import annotations

import asyncio
import json
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from orchestration.events import event_broker
from webapp.auth import require_user
from webapp.crud import get_run, get_step_runs, list_runs
from webapp.db import get_db
from webapp.models import User
from webapp.routes._common import render

router = APIRouter(prefix="/runs", tags=["runs"])


@router.get("")
def history(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    _: Annotated[User, Depends(require_user)],
):
    from webapp.models import Pipeline
    from sqlalchemy import select
    runs = list_runs(db, limit=100)
    pipelines = {p.id: p for p in db.scalars(select(Pipeline))}
    return render(request, "runs/history.html", runs=runs, pipelines=pipelines)


@router.get("/{run_id}")
def detail(
    run_id: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    _: Annotated[User, Depends(require_user)],
):
    run = get_run(db, run_id)
    if not run:
        raise HTTPException(404)
    steps = get_step_runs(db, run_id)
    from webapp.crud import get_pipeline
    return render(
        request,
        "runs/detail.html",
        run=run, steps=steps,
        pipeline=get_pipeline(db, run.pipeline_id),
    )


@router.get("/{run_id}/stream")
async def stream(run_id: str, request: Request):
    """SSE stream of step/run events - the UI subscribes and updates tiles live."""
    channel = f"run:{run_id}"
    q = await event_broker.subscribe(channel)

    async def _gen():
        # Initial ping so the browser opens the event source cleanly.
        yield "event: hello\ndata: {}\n\n"
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    payload = await asyncio.wait_for(q.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                data = json.loads(payload)
                yield f"event: {data.get('event', 'message')}\ndata: {payload}\n\n"
                if data.get("event") == "run.end":
                    break
        finally:
            await event_broker.unsubscribe(channel, q)

    return StreamingResponse(_gen(), media_type="text/event-stream")
