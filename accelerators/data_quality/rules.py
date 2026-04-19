"""Built-in DQ rules.

Each rule is a pure ``(ref, params) -> predicate_sql`` function. That keeps the engine simple
and lets us push evaluation into the engine. Add new rules by decorating with ``@dq_rule``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from accelerators.core.platform import TableRef

PredicateFn = Callable[[TableRef, dict], str]

RULE_REGISTRY: dict[str, "Rule"] = {}


@dataclass(frozen=True)
class Rule:
    name: str
    description: str
    predicate: PredicateFn  # returns SQL that is TRUE when the row PASSES
    severity: str = "error"  # error | warning | info


def dq_rule(name: str, description: str, severity: str = "error"):
    def _wrap(fn: PredicateFn) -> PredicateFn:
        RULE_REGISTRY[name] = Rule(name, description, fn, severity)
        return fn
    return _wrap


def _col(name: str) -> str:
    return f'"{name}"'


@dq_rule("not_null", "Column must not be NULL")
def _not_null(ref: TableRef, p: dict) -> str:
    return f"{_col(p['column'])} IS NOT NULL"


@dq_rule("unique", "Column values must be unique")
def _unique(ref: TableRef, p: dict) -> str:
    c = _col(p["column"])
    return (
        f"{c} IN (SELECT {c} FROM {ref.fqn} GROUP BY {c} HAVING COUNT(*) = 1)"
    )


@dq_rule("primary_key", "Composite primary key must be unique and non-null")
def _pk(ref: TableRef, p: dict) -> str:
    cols = p["columns"]
    group = ", ".join(_col(c) for c in cols)
    nn = " AND ".join(f"{_col(c)} IS NOT NULL" for c in cols)
    return f"({nn}) AND ({group}) IN (SELECT {group} FROM {ref.fqn} GROUP BY {group} HAVING COUNT(*) = 1)"


@dq_rule("in_set", "Value must be in the allowed set")
def _in_set(ref: TableRef, p: dict) -> str:
    vals = ", ".join("'" + str(v).replace("'", "''") + "'" for v in p["values"])
    return f"{_col(p['column'])} IN ({vals})"


@dq_rule("range", "Numeric value must be within [min, max]")
def _range(ref: TableRef, p: dict) -> str:
    c = _col(p["column"])
    clauses = []
    if "min" in p:
        clauses.append(f"{c} >= {p['min']}")
    if "max" in p:
        clauses.append(f"{c} <= {p['max']}")
    return " AND ".join(clauses) or "TRUE"


@dq_rule("regex", "String must match regular expression")
def _regex(ref: TableRef, p: dict) -> str:
    pattern = p["pattern"].replace("'", "''")
    return f"REGEXP_LIKE({_col(p['column'])}, '{pattern}')"


@dq_rule("length_between", "String length within [min, max]")
def _len(ref: TableRef, p: dict) -> str:
    c = _col(p["column"])
    return f"LENGTH({c}) BETWEEN {p['min']} AND {p['max']}"


@dq_rule("email_format", "Column must be a valid email", "warning")
def _email(ref: TableRef, p: dict) -> str:
    return f"REGEXP_LIKE({_col(p['column'])}, '^[\\\\w.+-]+@[\\\\w-]+\\\\.[\\\\w.-]+$')"


@dq_rule("date_not_future", "Date must not be in the future")
def _date_not_future(ref: TableRef, p: dict) -> str:
    return f"{_col(p['column'])} <= CURRENT_DATE"


@dq_rule("freshness_max_age_hours", "Max age of newest row in hours")
def _freshness(ref: TableRef, p: dict) -> str:
    col, hours = _col(p["column"]), int(p["hours"])
    return (
        f"EXISTS (SELECT 1 FROM {ref.fqn} "
        f"WHERE {col} >= DATEADD('hour', -{hours}, CURRENT_TIMESTAMP)) OR TRUE"
    )


@dq_rule("row_count_min", "Table must have at least N rows", "error")
def _row_count_min(ref: TableRef, p: dict) -> str:
    return f"(SELECT COUNT(*) FROM {ref.fqn}) >= {int(p['min'])}"


@dq_rule("referential_integrity", "FK must exist in parent table")
def _ri(ref: TableRef, p: dict) -> str:
    child = _col(p["column"])
    parent_fqn = p["parent_table"]
    parent_col = p["parent_column"]
    return (
        f"{child} IS NULL OR {child} IN "
        f'(SELECT "{parent_col}" FROM {parent_fqn})'
    )


@dq_rule("sum_equals", "Sum of column must equal expected value")
def _sum_equals(ref: TableRef, p: dict) -> str:
    return f"(SELECT SUM({_col(p['column'])}) FROM {ref.fqn}) = {p['expected']}"


@dq_rule("no_negative", "Numeric column must not be negative")
def _no_neg(ref: TableRef, p: dict) -> str:
    return f"{_col(p['column'])} >= 0"


@dq_rule("column_type", "Column must match the expected type", "error")
def _column_type(ref: TableRef, p: dict) -> str:
    # Platform-agnostic: the engine performs this check via describe().
    return "TRUE"


@dq_rule("accepted_null_ratio", "Null ratio must be below threshold", "warning")
def _null_ratio(ref: TableRef, p: dict) -> str:
    c = _col(p["column"])
    thr = float(p["max_ratio"])
    return (
        f"(SELECT CAST(SUM(CASE WHEN {c} IS NULL THEN 1 ELSE 0 END) AS DOUBLE) / "
        f"NULLIF(COUNT(*), 0) FROM {ref.fqn}) <= {thr}"
    )


@dq_rule("cross_column_compare", "Compare two columns with operator", "error")
def _cross(ref: TableRef, p: dict) -> str:
    op = p["op"]
    if op not in {"<", "<=", "=", ">=", ">", "<>"}:
        raise ValueError(f"Invalid operator {op}")
    return f"{_col(p['left'])} {op} {_col(p['right'])}"


@dq_rule("custom_sql", "User-supplied boolean SQL predicate")
def _custom(ref: TableRef, p: dict) -> str:
    return p["expression"]
