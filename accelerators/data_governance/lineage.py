"""OpenLineage-compatible lineage emitter.

Every accelerator step is wrapped by the studio; the emitter serializes start/complete events
to stdout, file, or an OpenLineage HTTP endpoint (Marquez, Datahub, Purview).
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from accelerators.core.logger import get_logger

log = get_logger(__name__)


class LineageEmitter:
    """Thin OpenLineage client. Use :meth:`start` / :meth:`complete` around a step."""

    def __init__(self, endpoint: str | None = None, namespace: str = "govdata", sink_path: str | None = None) -> None:
        self.endpoint = endpoint or os.environ.get("OPENLINEAGE_URL")
        self.namespace = namespace
        self.sink_path = sink_path

    def start(self, job_name: str, run_id: str | None = None, inputs: list[str] | None = None, outputs: list[str] | None = None) -> str:
        run_id = run_id or str(uuid.uuid4())
        self._emit(self._event("START", job_name, run_id, inputs or [], outputs or []))
        return run_id

    def complete(self, job_name: str, run_id: str, status: str = "COMPLETE", inputs: list[str] | None = None, outputs: list[str] | None = None, facets: dict[str, Any] | None = None) -> None:
        self._emit(self._event(status, job_name, run_id, inputs or [], outputs or [], facets or {}))

    def _event(self, event_type: str, job_name: str, run_id: str, inputs: list[str], outputs: list[str], facets: dict[str, Any] | None = None) -> dict[str, Any]:
        def _ds(name: str) -> dict[str, Any]:
            return {"namespace": self.namespace, "name": name}
        return {
            "eventType": event_type,
            "eventTime": datetime.now(timezone.utc).isoformat(),
            "producer": "https://github.com/govdata-accelerators",
            "run": {"runId": run_id, "facets": facets or {}},
            "job": {"namespace": self.namespace, "name": job_name},
            "inputs": [_ds(n) for n in inputs],
            "outputs": [_ds(n) for n in outputs],
        }

    def _emit(self, event: dict[str, Any]) -> None:
        payload = json.dumps(event)
        if self.sink_path:
            Path(self.sink_path).parent.mkdir(parents=True, exist_ok=True)
            with Path(self.sink_path).open("a") as fh:
                fh.write(payload + "\n")
        if self.endpoint:
            try:
                import urllib.request
                req = urllib.request.Request(
                    self.endpoint,
                    data=payload.encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                urllib.request.urlopen(req, timeout=5).read()  # noqa: S310
            except Exception as exc:
                log.warning("lineage.emit_failed", error=str(exc))
        else:
            log.info("lineage.event", **event)
