"""Catalog synchronization: push ownership, classification, tags & descriptions to the
platform's native catalog (Unity Catalog on Databricks, Horizon on Snowflake).

Inputs are declarative governance manifests - the source of truth - making the catalog a
read-through mirror that can be rebuilt from git (GitOps for governance).
"""
from __future__ import annotations

from typing import Any

from accelerators.core.base import Accelerator, AcceleratorResult
from accelerators.core.platform import TableRef
from accelerators.core.registry import register


@register("data_governance")
class GovernanceAgent(Accelerator):
    """Apply governance manifest to the platform.

    Spec::

        assets:
          - table: gov.citizen.benefits
            owner: dept-of-health
            classification: sensitive
            domain: citizen-services
            tags:
              data_classification: sensitive
              retention_years: "7"
              compliance: fedramp_moderate
            columns:
              ssn:
                tags: {pii: "true", pii_type: "ssn"}
                description: "Social Security Number - masked for non-privileged roles"
            grants:
              - role: analyst
                privileges: [SELECT]
              - role: steward
                privileges: [SELECT, MODIFY]
            row_filter:
              policy: county_scoping
              predicate: "county_code IN (SELECT county FROM access.user_county WHERE user = current_user())"
    """

    def _run(self) -> AcceleratorResult:
        assets = self.spec.get("assets", [])
        applied: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []

        for asset in assets:
            try:
                applied.append(self._apply_asset(asset))
            except Exception as exc:
                errors.append({"table": asset.get("table"), "error": str(exc)})
                self.log.exception("governance.apply_failed", table=asset.get("table"))

        return AcceleratorResult(
            accelerator=self.name,
            status="success" if not errors else "warning",
            metrics={"assets_processed": len(applied), "errors": len(errors)},
            artifacts={"applied": applied},
            issues=errors,
        )

    def _apply_asset(self, asset: dict[str, Any]) -> dict[str, Any]:
        ref = TableRef.parse(asset["table"])
        tags = dict(asset.get("tags", {}))
        # Promote first-class fields into tags so they appear in the catalog UI.
        for k in ("owner", "classification", "domain"):
            if asset.get(k):
                tags[k] = asset[k]

        column_tags = {c: v.get("tags", {}) for c, v in (asset.get("columns") or {}).items()}
        self.platform.apply_tags(ref, tags, column_tags)

        if asset.get("description"):
            desc = asset["description"].replace("'", "''")
            self.platform.execute_sql(f"COMMENT ON TABLE {ref.fqn} IS '{desc}'")
        for col_name, col_spec in (asset.get("columns") or {}).items():
            if col_spec.get("description"):
                desc = col_spec["description"].replace("'", "''")
                self.platform.execute_sql(
                    f'COMMENT ON COLUMN {ref.fqn}."{col_name}" IS \'{desc}\''
                )

        for grant in asset.get("grants", []):
            self.platform.grant(grant["role"], grant["privileges"], ref)

        if asset.get("row_filter"):
            rf = asset["row_filter"]
            self.platform.apply_row_filter(ref, rf["policy"], rf["predicate"])

        for col_name, col_spec in (asset.get("columns") or {}).items():
            if col_spec.get("mask"):
                mask = col_spec["mask"]
                self.platform.apply_column_mask(ref, col_name, mask["policy"], mask["expression"])

        return {"table": ref.fqn, "tags": tags, "columns": list(column_tags)}
