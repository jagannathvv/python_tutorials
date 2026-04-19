"""Base contract every accelerator implements.

An accelerator is a Lego block: it consumes a declarative ``spec`` dict, acts against a
``Platform``, and returns an :class:`AcceleratorResult`. That contract is what lets the studio
compose them into pipelines and emit a uniform audit trail.
"""
from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from accelerators.core.logger import get_logger
from accelerators.core.platform import Platform


@dataclass
class AcceleratorResult:
    accelerator: str
    status: str  # "success" | "failure" | "warning"
    metrics: dict[str, Any] = field(default_factory=dict)
    artifacts: dict[str, Any] = field(default_factory=dict)
    issues: list[dict[str, Any]] = field(default_factory=list)
    started_at: float = 0.0
    duration_ms: int = 0

    def ok(self) -> bool:
        return self.status == "success"

    def as_dict(self) -> dict[str, Any]:
        return {
            "accelerator": self.accelerator,
            "status": self.status,
            "metrics": self.metrics,
            "artifacts": self.artifacts,
            "issues": self.issues,
            "started_at": self.started_at,
            "duration_ms": self.duration_ms,
        }


class Accelerator(ABC):
    """Pluggable capability. Subclasses implement :meth:`_run`."""

    name: str = "accelerator"
    version: str = "1.0.0"

    def __init__(self, platform: Platform, spec: dict[str, Any] | None = None) -> None:
        self.platform = platform
        self.spec = spec or {}
        self.log = get_logger(f"accelerators.{self.name}")

    def run(self) -> AcceleratorResult:
        start = time.time()
        self.log.info("accelerator.start", name=self.name, version=self.version, platform=self.platform.name)
        try:
            result = self._run()
        except Exception as exc:
            self.log.exception("accelerator.failed", name=self.name, error=str(exc))
            result = AcceleratorResult(accelerator=self.name, status="failure", issues=[{"error": str(exc)}])
        result.started_at = start
        result.duration_ms = int((time.time() - start) * 1000)
        self.log.info(
            "accelerator.end",
            name=self.name,
            status=result.status,
            duration_ms=result.duration_ms,
            metrics=result.metrics,
        )
        return result

    @abstractmethod
    def _run(self) -> AcceleratorResult: ...
