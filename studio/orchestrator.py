"""Pipeline orchestrator.

Given a :class:`Pipeline`, resolves the platform, topologically orders steps, runs each
accelerator, emits OpenLineage events, aggregates results and returns a run report. Designed
to be invoked from CLI, a Databricks job, Airflow, or a Snowflake task.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from accelerators.core.base import AcceleratorResult
from accelerators.core.logger import get_logger, new_correlation_id
from accelerators.core.platform import PlatformFactory
from accelerators.core.registry import AcceleratorRegistry
from accelerators.data_governance.lineage import LineageEmitter
from studio.pipeline_builder import Pipeline, PipelineStep


@dataclass
class StepRun:
    step: str
    accelerator: str
    status: str
    attempts: int
    result: AcceleratorResult | None = None
    skipped_reason: str | None = None


@dataclass
class PipelineRun:
    pipeline: str
    run_id: str
    env: str
    platform: str
    started_at: float = 0.0
    finished_at: float = 0.0
    status: str = "pending"
    steps: list[StepRun] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "pipeline": self.pipeline,
            "run_id": self.run_id,
            "env": self.env,
            "platform": self.platform,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration_ms": int((self.finished_at - self.started_at) * 1000),
            "status": self.status,
            "steps": [
                {
                    "step": s.step,
                    "accelerator": s.accelerator,
                    "status": s.status,
                    "attempts": s.attempts,
                    "skipped_reason": s.skipped_reason,
                    "result": s.result.as_dict() if s.result else None,
                }
                for s in self.steps
            ],
        }


class Orchestrator:
    def __init__(self, pipeline: Pipeline, lineage: LineageEmitter | None = None) -> None:
        self.pipeline = pipeline
        self.log = get_logger("studio.orchestrator")
        self.lineage = lineage or LineageEmitter(namespace=pipeline.name)

    def run(self) -> PipelineRun:
        run_id = new_correlation_id()
        run = PipelineRun(
            pipeline=self.pipeline.name,
            run_id=run_id,
            env=self.pipeline.env,
            platform=self.pipeline.platform,
            started_at=time.time(),
        )
        platform = PlatformFactory.create(self.pipeline.platform, self.pipeline.platform_config)
        self.lineage.start(self.pipeline.name, run_id=run_id)
        self.log.info("pipeline.start", pipeline=self.pipeline.name, env=self.pipeline.env, run_id=run_id)

        failed: set[str] = set()
        for step in self.pipeline.topological_order():
            if any(dep in failed for dep in step.depends_on):
                run.steps.append(StepRun(step.name, step.accelerator, "skipped", 0, None, "upstream_failure"))
                continue

            attempts = 0
            last_result: AcceleratorResult | None = None
            while attempts <= step.retry:
                attempts += 1
                try:
                    impl = AcceleratorRegistry.get(step.accelerator)
                except KeyError as exc:
                    self.log.error("orchestrator.unknown_accelerator", step=step.name, error=str(exc))
                    run.steps.append(StepRun(step.name, step.accelerator, "failure", attempts))
                    failed.add(step.name)
                    break
                accelerator = impl(platform, step.spec)
                last_result = accelerator.run()
                if last_result.ok() or last_result.status == "warning":
                    break

            if last_result is None:
                continue
            status = last_result.status
            if status == "failure" and step.on_failure in {"continue", "warn"}:
                status = "warning"
            run.steps.append(StepRun(step.name, step.accelerator, status, attempts, last_result))
            if status == "failure":
                failed.add(step.name)

        platform.close()
        any_failure = any(s.status == "failure" for s in run.steps)
        any_warning = any(s.status == "warning" for s in run.steps)
        run.status = "failure" if any_failure else ("warning" if any_warning else "success")
        run.finished_at = time.time()

        self.lineage.complete(
            self.pipeline.name, run_id,
            status="FAIL" if run.status == "failure" else "COMPLETE",
        )
        self.log.info("pipeline.end", run_id=run_id, status=run.status, steps=len(run.steps))
        self._notify(run)
        return run

    def _notify(self, run: PipelineRun) -> None:
        n = self.pipeline.notifications
        if not n:
            return
        payload = json.dumps({"text": f"Pipeline `{run.pipeline}` ({run.env}) finished: *{run.status.upper()}*"}).encode()
        for key in ("slack_webhook", "teams_webhook"):
            url = n.get(key)
            if not url:
                continue
            try:
                import urllib.request
                req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
                urllib.request.urlopen(req, timeout=5).read()  # noqa: S310
            except Exception as exc:
                self.log.warning("notification.failed", sink=key, error=str(exc))
