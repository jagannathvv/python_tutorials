"""Rule engine that evaluates DQ checks on the platform and optionally quarantines failures.

Results follow the ISO 8000 / DAMA dimensions (completeness, validity, uniqueness,
consistency, timeliness, accuracy) so public-sector data stewards get something familiar.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from accelerators.core.base import Accelerator, AcceleratorResult
from accelerators.core.platform import TableRef
from accelerators.core.registry import register
from accelerators.data_quality.rules import RULE_REGISTRY


@dataclass
class RuleResult:
    rule: str
    column: str | None
    severity: str
    dimension: str
    total: int
    failed: int
    passed: int
    pass_rate: float
    predicate_sql: str
    status: str  # "pass" | "warn" | "fail"
    threshold: float = 1.0
    quarantine_table: str | None = None
    details: dict[str, Any] = field(default_factory=dict)


_DIMENSION_MAP = {
    "not_null": "completeness",
    "unique": "uniqueness",
    "primary_key": "uniqueness",
    "in_set": "validity",
    "range": "validity",
    "regex": "validity",
    "length_between": "validity",
    "email_format": "validity",
    "date_not_future": "timeliness",
    "freshness_max_age_hours": "timeliness",
    "row_count_min": "completeness",
    "referential_integrity": "consistency",
    "sum_equals": "accuracy",
    "no_negative": "validity",
    "column_type": "validity",
    "accepted_null_ratio": "completeness",
    "cross_column_compare": "consistency",
    "custom_sql": "accuracy",
}


@register("data_quality")
class RuleEngine(Accelerator):
    """Evaluate DQ rules and publish a score + quarantine failures.

    Spec::

        table: catalog.schema.name
        quarantine_table: catalog.schema.name__quarantine   # optional
        fail_fast: false
        rules:
          - type: not_null
            column: ssn
            threshold: 1.0             # required pass rate
          - type: in_set
            column: status
            values: [APPROVED, PENDING, DENIED]
          - type: referential_integrity
            column: county_code
            parent_table: ref.county
            parent_column: code
    """

    def _run(self) -> AcceleratorResult:
        ref = TableRef.parse(self.spec["table"])
        rules = self.spec.get("rules", [])
        quarantine_table = self.spec.get("quarantine_table")
        fail_fast = self.spec.get("fail_fast", False)

        results: list[RuleResult] = []
        any_fail = False
        dim_scores: dict[str, list[float]] = {}

        for spec in rules:
            rtype = spec["type"]
            if rtype not in RULE_REGISTRY:
                self.log.warning("rule.unknown", type=rtype)
                continue
            rule = RULE_REGISTRY[rtype]
            predicate = rule.predicate(ref, spec)
            threshold = float(spec.get("threshold", 1.0))

            total_row_level_rule = rtype not in {"row_count_min", "sum_equals", "accepted_null_ratio"}
            if total_row_level_rule:
                counts_sql = (
                    f"SELECT COUNT(*) AS total, "
                    f"SUM(CASE WHEN {predicate} THEN 0 ELSE 1 END) AS failed FROM {ref.fqn}"
                )
                row = self.platform.execute_sql(counts_sql)[0]
                row = {k.lower(): v for k, v in row.items()}
                total = int(row.get("total") or 0)
                failed = int(row.get("failed") or 0)
                passed = total - failed
                pass_rate = (passed / total) if total else 1.0
            else:
                sql = f"SELECT CASE WHEN {predicate} THEN 0 ELSE 1 END AS failed"
                row = self.platform.execute_sql(sql)[0]
                row = {k.lower(): v for k, v in row.items()}
                failed = int(row.get("failed") or 0)
                total, passed = 1, 1 - failed
                pass_rate = float(passed)

            severity = spec.get("severity", rule.severity)
            if pass_rate >= threshold:
                status = "pass"
            elif severity == "warning":
                status = "warn"
            else:
                status = "fail"
                any_fail = True

            dim = _DIMENSION_MAP.get(rtype, "accuracy")
            dim_scores.setdefault(dim, []).append(pass_rate)

            q_table = None
            if failed > 0 and quarantine_table and total_row_level_rule:
                q_table = self._quarantine(ref, predicate, rtype, spec, quarantine_table)

            results.append(RuleResult(
                rule=rtype,
                column=spec.get("column") or ",".join(spec.get("columns", [])) or None,
                severity=severity,
                dimension=dim,
                total=total,
                failed=failed,
                passed=passed,
                pass_rate=pass_rate,
                predicate_sql=predicate,
                status=status,
                threshold=threshold,
                quarantine_table=q_table,
            ))

            if any_fail and fail_fast:
                break

        dim_summary = {d: sum(vs) / len(vs) for d, vs in dim_scores.items()}
        overall = sum(r.pass_rate for r in results) / len(results) if results else 1.0

        return AcceleratorResult(
            accelerator=self.name,
            status="failure" if any_fail else ("warning" if any(r.status == "warn" for r in results) else "success"),
            metrics={
                "overall_score": round(overall, 4),
                "dimension_scores": {k: round(v, 4) for k, v in dim_summary.items()},
                "rule_count": len(results),
                "failed_rules": sum(1 for r in results if r.status == "fail"),
                "total_failed_rows": sum(r.failed for r in results),
            },
            artifacts={"results": [r.__dict__ for r in results]},
            issues=[r.__dict__ for r in results if r.status != "pass"],
        )

    def _quarantine(self, ref: TableRef, predicate: str, rtype: str, spec: dict[str, Any], q_fqn: str) -> str:
        """Append failing rows to a quarantine table annotated with the rule name."""
        q_ref = TableRef.parse(q_fqn)
        insert_sql = (
            f"INSERT INTO {q_ref.fqn} "
            f"SELECT *, '{rtype}' AS dq_rule, "
            f"'{spec.get('column', '')}' AS dq_column, "
            "CURRENT_TIMESTAMP AS dq_quarantined_at "
            f"FROM {ref.fqn} WHERE NOT ({predicate})"
        )
        try:
            self.platform.execute_sql(insert_sql)
        except Exception as exc:
            self.log.warning("quarantine.failed", table=q_fqn, error=str(exc))
            return ""
        return q_fqn
