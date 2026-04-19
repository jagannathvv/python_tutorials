"""Data contracts & schema validation.

A contract is a YAML/JSON spec that pins the expected schema, PK, FKs, row-count bounds and
backward-compatibility rules. This accelerator verifies the physical table matches the
contract and fails the pipeline on breaking changes - the guardrail for producer/consumer
agreements between agencies.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from accelerators.core.base import Accelerator, AcceleratorResult
from accelerators.core.platform import TableRef
from accelerators.core.registry import register


@dataclass
class ColumnContract:
    name: str
    type: str
    nullable: bool = True
    description: str = ""
    pii: bool = False


@dataclass
class SchemaContract:
    table: str
    owner: str
    columns: list[ColumnContract]
    primary_key: list[str] = field(default_factory=list)
    foreign_keys: list[dict[str, Any]] = field(default_factory=list)
    row_count_min: int | None = None
    row_count_max: int | None = None
    allow_additional_columns: bool = False
    classification: str = "internal"  # public | internal | sensitive | restricted


_TYPE_ALIASES = {
    "int": {"int", "integer", "int32"},
    "bigint": {"bigint", "long", "int64"},
    "string": {"string", "varchar", "text", "char"},
    "double": {"double", "float64"},
    "float": {"float", "float32", "real"},
    "decimal": {"decimal", "numeric", "number"},
    "boolean": {"boolean", "bool"},
    "date": {"date"},
    "timestamp": {"timestamp", "timestamp_ntz", "timestamp_ltz", "datetime"},
}


def _types_compatible(expected: str, actual: str) -> bool:
    e = expected.lower().split("(")[0].strip()
    a = actual.lower().split("(")[0].strip()
    if e == a:
        return True
    for _, aliases in _TYPE_ALIASES.items():
        if e in aliases and a in aliases:
            return True
    return False


@register("data_validation")
class ContractValidator(Accelerator):
    """Check physical table against a schema contract.

    Spec::

        contract:
          table: gov.citizen.benefits
          owner: dept-of-health
          classification: sensitive
          primary_key: [claim_id]
          foreign_keys:
            - column: county_code
              parent_table: gov.ref.county
              parent_column: code
          columns:
            - {name: claim_id, type: bigint, nullable: false}
            - {name: ssn, type: string, pii: true}
            - ...
    """

    def _run(self) -> AcceleratorResult:
        contract = self._parse_contract(self.spec["contract"])
        ref = TableRef.parse(contract.table)
        issues: list[dict[str, Any]] = []

        if not self.platform.table_exists(ref):
            return AcceleratorResult(
                accelerator=self.name,
                status="failure",
                issues=[{"severity": "error", "message": f"Table {ref.fqn} does not exist"}],
            )

        physical = {c["name"].lower(): c for c in self.platform.describe(ref)}
        contract_cols = {c.name.lower(): c for c in contract.columns}

        for name, col in contract_cols.items():
            if name not in physical:
                issues.append({"severity": "error", "type": "missing_column", "column": name})
                continue
            phys = physical[name]
            if not _types_compatible(col.type, phys["type"]):
                issues.append({
                    "severity": "error",
                    "type": "type_mismatch",
                    "column": name,
                    "expected": col.type,
                    "actual": phys["type"],
                })
            if not col.nullable and phys.get("nullable", True):
                issues.append({
                    "severity": "warning",
                    "type": "nullable_mismatch",
                    "column": name,
                })

        extra = [c for c in physical if c not in contract_cols]
        if extra and not contract.allow_additional_columns:
            issues.append({"severity": "warning", "type": "extra_columns", "columns": extra})

        if contract.primary_key:
            pk_cols = ", ".join(f'"{c}"' for c in contract.primary_key)
            nn_clauses = " AND ".join(f'"{c}" IS NOT NULL' for c in contract.primary_key)
            sql = (
                f"SELECT COUNT(*) - COUNT(DISTINCT {pk_cols}) AS dupes, "
                f"SUM(CASE WHEN NOT ({nn_clauses}) THEN 1 ELSE 0 END) AS nulls "
                f"FROM {ref.fqn}"
            )
            row = {k.lower(): v for k, v in self.platform.execute_sql(sql)[0].items()}
            if int(row.get("dupes") or 0) > 0:
                issues.append({"severity": "error", "type": "pk_duplicates", "count": row["dupes"]})
            if int(row.get("nulls") or 0) > 0:
                issues.append({"severity": "error", "type": "pk_null", "count": row["nulls"]})

        for fk in contract.foreign_keys:
            col, parent_tbl, parent_col = fk["column"], fk["parent_table"], fk["parent_column"]
            sql = (
                f'SELECT COUNT(*) AS orphans FROM {ref.fqn} c '
                f'LEFT JOIN {parent_tbl} p ON c."{col}" = p."{parent_col}" '
                f'WHERE c."{col}" IS NOT NULL AND p."{parent_col}" IS NULL'
            )
            row = {k.lower(): v for k, v in self.platform.execute_sql(sql)[0].items()}
            if int(row.get("orphans") or 0) > 0:
                issues.append({
                    "severity": "error", "type": "fk_orphans",
                    "column": col, "parent": parent_tbl, "count": row["orphans"],
                })

        row_count = self.platform.row_count(ref)
        if contract.row_count_min is not None and row_count < contract.row_count_min:
            issues.append({"severity": "error", "type": "row_count_below_min", "actual": row_count, "min": contract.row_count_min})
        if contract.row_count_max is not None and row_count > contract.row_count_max:
            issues.append({"severity": "warning", "type": "row_count_above_max", "actual": row_count, "max": contract.row_count_max})

        has_errors = any(i["severity"] == "error" for i in issues)
        has_warnings = any(i["severity"] == "warning" for i in issues)

        return AcceleratorResult(
            accelerator=self.name,
            status="failure" if has_errors else ("warning" if has_warnings else "success"),
            metrics={
                "issue_count": len(issues),
                "errors": sum(1 for i in issues if i["severity"] == "error"),
                "warnings": sum(1 for i in issues if i["severity"] == "warning"),
                "row_count": row_count,
            },
            issues=issues,
            artifacts={"contract": self.spec["contract"]},
        )

    @staticmethod
    def _parse_contract(spec: dict[str, Any]) -> SchemaContract:
        columns = [ColumnContract(**c) for c in spec.get("columns", [])]
        return SchemaContract(
            table=spec["table"],
            owner=spec.get("owner", ""),
            columns=columns,
            primary_key=spec.get("primary_key", []),
            foreign_keys=spec.get("foreign_keys", []),
            row_count_min=spec.get("row_count_min"),
            row_count_max=spec.get("row_count_max"),
            allow_additional_columns=spec.get("allow_additional_columns", False),
            classification=spec.get("classification", "internal"),
        )
