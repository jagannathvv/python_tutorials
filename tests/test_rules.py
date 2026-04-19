"""Unit tests for DQ rule SQL generation."""
from __future__ import annotations

from accelerators.core.platform import TableRef
from accelerators.data_quality.rules import RULE_REGISTRY


REF = TableRef.parse("db.sch.t")


def test_builtin_rules_are_registered():
    for expected in [
        "not_null", "unique", "primary_key", "in_set", "range", "regex",
        "email_format", "length_between", "referential_integrity",
        "row_count_min", "accepted_null_ratio", "cross_column_compare",
    ]:
        assert expected in RULE_REGISTRY, f"Missing rule: {expected}"


def test_not_null_predicate():
    sql = RULE_REGISTRY["not_null"].predicate(REF, {"column": "ssn"})
    assert sql == '"ssn" IS NOT NULL'


def test_in_set_quotes_values():
    sql = RULE_REGISTRY["in_set"].predicate(REF, {"column": "s", "values": ["A", "O'BRIEN"]})
    assert "'O''BRIEN'" in sql


def test_range_composes_min_max():
    sql = RULE_REGISTRY["range"].predicate(REF, {"column": "x", "min": 0, "max": 10})
    assert '"x" >= 0' in sql and '"x" <= 10' in sql


def test_invalid_operator_rejected():
    try:
        RULE_REGISTRY["cross_column_compare"].predicate(REF, {"left": "a", "right": "b", "op": ";DROP"})
    except ValueError:
        return
    raise AssertionError("Expected ValueError on invalid operator")
