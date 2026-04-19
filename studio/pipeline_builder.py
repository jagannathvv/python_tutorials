"""Declarative pipeline model.

A pipeline manifest is a YAML document listing ordered ``steps``; each step is an accelerator
invocation. Dependencies are expressed explicitly with ``depends_on`` so the orchestrator can
build a DAG and short-circuit on upstream failures.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class PipelineStep:
    name: str
    accelerator: str
    spec: dict[str, Any] = field(default_factory=dict)
    depends_on: list[str] = field(default_factory=list)
    on_failure: str = "fail"     # fail | continue | warn
    retry: int = 0
    timeout_seconds: int | None = None
    tags: dict[str, str] = field(default_factory=dict)


@dataclass
class Pipeline:
    name: str
    description: str = ""
    platform: str = "databricks"
    platform_config: dict[str, Any] = field(default_factory=dict)
    env: str = "dev"
    steps: list[PipelineStep] = field(default_factory=list)
    compliance: dict[str, Any] = field(default_factory=dict)
    notifications: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Pipeline":
        steps = [PipelineStep(**s) for s in data.get("steps", [])]
        return cls(
            name=data["name"],
            description=data.get("description", ""),
            platform=data.get("platform", "databricks"),
            platform_config=data.get("platform_config", {}) or {},
            env=data.get("env", "dev"),
            steps=steps,
            compliance=data.get("compliance", {}) or {},
            notifications=data.get("notifications", {}) or {},
            metadata=data.get("metadata", {}) or {},
        )

    def topological_order(self) -> list[PipelineStep]:
        """Return a deterministic execution order honoring ``depends_on``."""
        by_name = {s.name: s for s in self.steps}
        visited: set[str] = set()
        order: list[PipelineStep] = []

        def _visit(step: PipelineStep, stack: set[str]) -> None:
            if step.name in visited:
                return
            if step.name in stack:
                raise ValueError(f"Cyclic dependency detected at step '{step.name}'")
            stack.add(step.name)
            for d in step.depends_on:
                if d not in by_name:
                    raise KeyError(f"Step '{step.name}' depends on unknown step '{d}'")
                _visit(by_name[d], stack)
            stack.remove(step.name)
            visited.add(step.name)
            order.append(step)

        for step in self.steps:
            _visit(step, set())
        return order
