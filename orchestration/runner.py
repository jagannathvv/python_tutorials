"""Runs a pipeline whose definition lives in the database.

Bridges the DB-backed ``Pipeline`` ORM model to the existing ``studio.Orchestrator``. Emits
live events so the UI can show step-by-step progress without polling.
"""
from __future__ import annotations

import io
import logging
import traceback
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from accelerators.core.logger import get_logger
from orchestration.events import event_broker
from studio.orchestrator import Orchestrator
from studio.pipeline_builder import Pipeline as StudioPipeline
from webapp.crud import mark_run
from webapp.models import Pipeline as DBPipeline
from webapp.models import PipelineRun, StepRun

log = get_logger("orchestration.runner")


def _db_pipeline_to_manifest(p: DBPipeline) -> dict[str, Any]:
    """Translate the ORM pipeline into the dict the studio orchestrator consumes."""
    platform = p.platform
    return {
        "name": p.name,
        "description": p.description,
        "env": p.env,
        "platform": platform.provider,
        "platform_config": platform.config_json or {},
        "notifications": p.notifications_json or {},
        "steps": [
            {
                "name": s.name,
                "accelerator": s.accelerator,
                "spec": s.spec_json or {},
                "depends_on": s.depends_on_json or [],
                "on_failure": s.on_failure,
                "retry": s.retry,
                "timeout_seconds": s.timeout_seconds,
            }
            for s in sorted(p.steps, key=lambda x: x.position)
            if s.is_enabled
        ],
    }


class _MemoryLogHandler(logging.Handler):
    """Collects log lines per step so the UI can show them without a log backend."""

    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self.buffer = io.StringIO()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.buffer.write(self.format(record) + "\n")
        except Exception:
            pass

    def drain(self) -> str:
        value = self.buffer.getvalue()
        self.buffer = io.StringIO()
        return value


class DBPipelineRunner:
    """Executes a PipelineRun row end-to-end."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self._log_handler = _MemoryLogHandler()
        self._log_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))

    def execute(self, run: PipelineRun) -> None:
        pipeline = self.db.get(DBPipeline, run.pipeline_id)
        if pipeline is None:
            mark_run(self.db, run, status="failure", summary="Pipeline was deleted before it could start")
            return

        self._attach_log_capture()
        mark_run(self.db, run, status="running")
        self._publish(run, "run.start", {"pipeline": pipeline.name, "steps": len(pipeline.steps)})

        try:
            manifest = _db_pipeline_to_manifest(pipeline)
            studio_pipeline = StudioPipeline.from_dict(manifest)

            step_rows: dict[str, StepRun] = {}
            for s in studio_pipeline.steps:
                row = StepRun(
                    pipeline_run_id=run.id,
                    step_name=s.name,
                    accelerator=s.accelerator,
                    status="pending",
                )
                self.db.add(row)
                step_rows[s.name] = row
            self.db.commit()

            orch = Orchestrator(studio_pipeline)
            orch_run = orch.run()

            # Hydrate per-step rows from orchestrator output.
            for sr in orch_run.steps:
                row = step_rows.get(sr.step)
                if not row:
                    continue
                row.status = sr.status
                row.attempts = sr.attempts
                row.started_at = datetime.fromtimestamp(sr.result.started_at, tz=timezone.utc) if sr.result and sr.result.started_at else None
                row.finished_at = row.started_at
                row.duration_ms = sr.result.duration_ms if sr.result else None
                row.metrics_json = sr.result.metrics if sr.result else {}
                row.issues_json = sr.result.issues if sr.result else []
                row.logs_text = self._log_handler.drain()
                self._publish(run, "step.end", {
                    "step": sr.step,
                    "accelerator": sr.accelerator,
                    "status": sr.status,
                    "duration_ms": row.duration_ms,
                    "metrics": row.metrics_json,
                })
            self.db.commit()

            summary = _summarise(orch_run.as_dict())
            mark_run(self.db, run, status=orch_run.status, summary=summary, report=orch_run.as_dict())
            self._publish(run, "run.end", {"status": orch_run.status, "summary": summary})

        except Exception as exc:
            tb = traceback.format_exc()
            log.exception("runner.failed", run_id=run.id, error=str(exc))
            mark_run(self.db, run, status="failure", summary=str(exc), report={"error": str(exc), "traceback": tb})
            self._publish(run, "run.end", {"status": "failure", "summary": str(exc)})
        finally:
            self._detach_log_capture()

    # ---- helpers -----------------------------------------------------------
    def _publish(self, run: PipelineRun, event: str, payload: dict[str, Any]) -> None:
        event_broker.publish_nowait(
            f"run:{run.id}",
            {"event": event, "run_id": run.id, "ts": datetime.now(timezone.utc).isoformat(), **payload},
        )

    def _attach_log_capture(self) -> None:
        root = logging.getLogger()
        root.addHandler(self._log_handler)
        root.setLevel(logging.INFO)

    def _detach_log_capture(self) -> None:
        logging.getLogger().removeHandler(self._log_handler)


def _summarise(report: dict[str, Any]) -> str:
    total = len(report.get("steps", []))
    ok = sum(1 for s in report.get("steps", []) if s["status"] == "success")
    warn = sum(1 for s in report.get("steps", []) if s["status"] == "warning")
    fail = sum(1 for s in report.get("steps", []) if s["status"] == "failure")
    return f"{ok}/{total} steps succeeded, {warn} warnings, {fail} failed"
