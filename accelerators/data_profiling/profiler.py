"""Automated column- and table-level profiling for Databricks & Snowflake.

Emits a canonical ``TableProfile`` that downstream DQ rules, catalog sync and observability
reuse. Heavy lifting pushes down to the engine via SQL — no pulling data into the driver.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from accelerators.core.base import Accelerator, AcceleratorResult
from accelerators.core.platform import TableRef
from accelerators.core.registry import register

_NUMERIC_TYPES = {
    "int", "integer", "bigint", "smallint", "tinyint", "byte", "short", "long",
    "float", "double", "decimal", "numeric", "number", "real",
}
_STRING_TYPES = {"string", "varchar", "char", "text"}
_DATE_TYPES = {"date", "timestamp", "timestamp_ntz", "timestamp_ltz", "datetime"}


def _is_numeric(dtype: str) -> bool:
    d = dtype.lower().split("(")[0].strip()
    return d in _NUMERIC_TYPES


def _is_string(dtype: str) -> bool:
    d = dtype.lower().split("(")[0].strip()
    return d in _STRING_TYPES


def _is_date(dtype: str) -> bool:
    d = dtype.lower().split("(")[0].strip()
    return d in _DATE_TYPES


@dataclass
class ColumnProfile:
    name: str
    data_type: str
    null_count: int = 0
    null_pct: float = 0.0
    distinct_count: int = 0
    distinct_pct: float = 0.0
    min_value: Any = None
    max_value: Any = None
    mean: float | None = None
    stddev: float | None = None
    p25: float | None = None
    p50: float | None = None
    p75: float | None = None
    p95: float | None = None
    min_length: int | None = None
    max_length: int | None = None
    top_values: list[dict[str, Any]] = field(default_factory=list)
    suspected_pii: bool = False
    inferred_semantic_type: str | None = None


@dataclass
class TableProfile:
    table: str
    row_count: int
    column_count: int
    generated_at: str
    columns: list[ColumnProfile] = field(default_factory=list)

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(asdict(self), indent=indent, default=str)


@register("data_profiling")
class Profiler(Accelerator):
    """Accelerator entrypoint for profiling.

    Spec::

        table: catalog.schema.name
        sample_rows: 0                # 0 = full scan
        top_n: 10                     # top-N frequency buckets
        output_path: s3://.../profile.json
    """

    def _run(self) -> AcceleratorResult:
        table_fqn = self.spec["table"]
        ref = TableRef.parse(table_fqn)
        profile = self.profile(ref, sample_rows=self.spec.get("sample_rows", 0), top_n=self.spec.get("top_n", 10))

        artifacts: dict[str, Any] = {"profile": asdict(profile)}
        output_path = self.spec.get("output_path")
        if output_path:
            Path(output_path).parent.mkdir(parents=True, exist_ok=True)
            Path(output_path).write_text(profile.to_json())
            artifacts["output_path"] = output_path

        return AcceleratorResult(
            accelerator=self.name,
            status="success",
            metrics={"row_count": profile.row_count, "column_count": profile.column_count},
            artifacts=artifacts,
        )

    def profile(self, ref: TableRef, *, sample_rows: int = 0, top_n: int = 10) -> TableProfile:
        from datetime import datetime, timezone
        columns_meta = self.platform.describe(ref)
        row_count = self.platform.row_count(ref)

        source = ref.fqn
        if sample_rows and row_count > sample_rows:
            source = f"(SELECT * FROM {ref.fqn} TABLESAMPLE ({sample_rows} ROWS)) _samp"

        col_profiles: list[ColumnProfile] = []
        for meta in columns_meta:
            col_profiles.append(self._profile_column(source, meta, row_count, top_n))

        return TableProfile(
            table=ref.fqn,
            row_count=row_count,
            column_count=len(columns_meta),
            generated_at=datetime.now(timezone.utc).isoformat(),
            columns=col_profiles,
        )

    def _profile_column(self, source: str, meta: dict[str, Any], row_count: int, top_n: int) -> ColumnProfile:
        name = meta["name"]
        dtype = meta["type"]
        cp = ColumnProfile(name=name, data_type=dtype)

        base = f'SELECT COUNT(*) AS row_count, COUNT("{name}") AS non_null, COUNT(DISTINCT "{name}") AS distinct_count FROM {source}'
        row = self.platform.execute_sql(base)[0]
        row = {k.lower(): v for k, v in row.items()}
        non_null = int(row.get("non_null", 0))
        cp.null_count = int(row.get("row_count", 0)) - non_null
        cp.null_pct = (cp.null_count / row_count) if row_count else 0.0
        cp.distinct_count = int(row.get("distinct_count", 0))
        cp.distinct_pct = (cp.distinct_count / non_null) if non_null else 0.0

        if _is_numeric(dtype):
            stats_sql = (
                f'SELECT MIN("{name}") AS mn, MAX("{name}") AS mx, '
                f'AVG(CAST("{name}" AS DOUBLE)) AS mean, STDDEV(CAST("{name}" AS DOUBLE)) AS sd '
                f"FROM {source}"
            )
            s = {k.lower(): v for k, v in self.platform.execute_sql(stats_sql)[0].items()}
            cp.min_value, cp.max_value = s.get("mn"), s.get("mx")
            cp.mean, cp.stddev = s.get("mean"), s.get("sd")
            pct_sql = (
                f'SELECT PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY "{name}") AS p25, '
                f'PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY "{name}") AS p50, '
                f'PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY "{name}") AS p75, '
                f'PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY "{name}") AS p95 '
                f"FROM {source}"
            )
            try:
                p = {k.lower(): v for k, v in self.platform.execute_sql(pct_sql)[0].items()}
                cp.p25, cp.p50, cp.p75, cp.p95 = p.get("p25"), p.get("p50"), p.get("p75"), p.get("p95")
            except Exception:
                pass
        elif _is_string(dtype):
            s_sql = (
                f'SELECT MIN(LENGTH("{name}")) AS mn, MAX(LENGTH("{name}")) AS mx FROM {source}'
            )
            s = {k.lower(): v for k, v in self.platform.execute_sql(s_sql)[0].items()}
            cp.min_length, cp.max_length = s.get("mn"), s.get("mx")
            cp.inferred_semantic_type = self._infer_semantic_type(name, source)
            cp.suspected_pii = cp.inferred_semantic_type in {"email", "ssn", "phone", "credit_card"}
        elif _is_date(dtype):
            d_sql = f'SELECT MIN("{name}") AS mn, MAX("{name}") AS mx FROM {source}'
            d = {k.lower(): v for k, v in self.platform.execute_sql(d_sql)[0].items()}
            cp.min_value, cp.max_value = d.get("mn"), d.get("mx")

        if top_n and cp.distinct_count and cp.distinct_count <= 10000:
            top_sql = (
                f'SELECT "{name}" AS v, COUNT(*) AS c FROM {source} '
                f'WHERE "{name}" IS NOT NULL GROUP BY "{name}" ORDER BY c DESC LIMIT {top_n}'
            )
            try:
                rows = self.platform.execute_sql(top_sql)
                cp.top_values = [{"value": r.get("V", r.get("v")), "count": int(r.get("C", r.get("c")))} for r in rows]
            except Exception:
                pass
        return cp

    def _infer_semantic_type(self, column: str, source: str) -> str | None:
        """Pattern-match a small sample to label email/ssn/phone/etc."""
        sample_sql = f'SELECT "{column}" AS v FROM {source} WHERE "{column}" IS NOT NULL LIMIT 50'
        try:
            sample = self.platform.execute_sql(sample_sql)
        except Exception:
            return None
        if not sample:
            return None

        import re
        patterns = {
            "email": re.compile(r"^[\w.+-]+@[\w-]+\.[\w.-]+$"),
            "ssn": re.compile(r"^\d{3}-\d{2}-\d{4}$"),
            "phone": re.compile(r"^\+?\d[\d\s\-().]{7,}$"),
            "credit_card": re.compile(r"^\d{13,19}$"),
            "zip_us": re.compile(r"^\d{5}(-\d{4})?$"),
            "uuid": re.compile(r"^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$", re.I),
        }
        hit_counts: dict[str, int] = {}
        for row in sample:
            raw = next(iter(row.values()))
            val = str(raw) if raw is not None else ""
            for label, pat in patterns.items():
                if pat.match(val):
                    hit_counts[label] = hit_counts.get(label, 0) + 1
        if not hit_counts:
            return None
        label, hits = max(hit_counts.items(), key=lambda kv: kv[1])
        return label if hits / len(sample) >= 0.8 else None
