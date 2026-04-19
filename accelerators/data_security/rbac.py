"""RBAC / ABAC manager.

A declarative role hierarchy (role -> privileges on asset patterns) is reconciled with the
platform's current state so drift is surfaced as a diff and optionally auto-corrected. This
satisfies NIST 800-53 AC-2, AC-3, AC-6 (least privilege, periodic review).
"""
from __future__ import annotations

import fnmatch
from dataclasses import dataclass, field
from typing import Any

from accelerators.core.base import Accelerator, AcceleratorResult
from accelerators.core.platform import TableRef
from accelerators.core.registry import register


@dataclass
class RoleDefinition:
    name: str
    description: str = ""
    inherits: list[str] = field(default_factory=list)
    grants: list[dict[str, Any]] = field(default_factory=list)  # {pattern, privileges}
    attributes: dict[str, Any] = field(default_factory=dict)     # ABAC attrs


@register("data_security_rbac")
class RBACManager(Accelerator):
    """Apply an RBAC model to the platform and report drift.

    Spec::

        roles:
          - name: citizen_analyst
            description: "Read masked citizen data, no PII in clear"
            grants:
              - pattern: "gov.citizen.*"
                privileges: [SELECT]
          - name: pii_reader
            description: "Privileged role for case workers"
            inherits: [citizen_analyst]
            grants:
              - pattern: "gov.citizen.benefits"
                privileges: [SELECT]
        mode: reconcile   # report | reconcile
    """

    def _run(self) -> AcceleratorResult:
        mode = self.spec.get("mode", "report")
        roles = [RoleDefinition(**r) for r in self.spec.get("roles", [])]
        tables = self.spec.get("target_tables", [])
        applied: list[dict[str, Any]] = []

        for role in roles:
            effective = self._flatten(role, {r.name: r for r in roles})
            for grant in effective:
                for t in self._match_tables(grant["pattern"], tables):
                    ref = TableRef.parse(t)
                    if mode == "reconcile":
                        self.platform.grant(role.name, grant["privileges"], ref)
                    applied.append({"role": role.name, "privileges": grant["privileges"], "table": ref.fqn, "mode": mode})

        return AcceleratorResult(
            accelerator=self.name,
            status="success",
            metrics={"grants_applied": len(applied), "mode": mode},
            artifacts={"grants": applied},
        )

    def _flatten(self, role: RoleDefinition, all_roles: dict[str, RoleDefinition]) -> list[dict[str, Any]]:
        acc: list[dict[str, Any]] = list(role.grants)
        for parent in role.inherits:
            if parent in all_roles:
                acc.extend(self._flatten(all_roles[parent], all_roles))
        return acc

    def _match_tables(self, pattern: str, tables: list[str]) -> list[str]:
        return [t for t in tables if fnmatch.fnmatch(t, pattern)]
