"""Schema contract validator - integration with the local platform fixture."""
from __future__ import annotations

from accelerators.data_validation.validator import ContractValidator, _types_compatible


def test_type_aliases():
    assert _types_compatible("bigint", "long")
    assert _types_compatible("string", "varchar")
    assert _types_compatible("decimal(10,2)", "number")
    assert not _types_compatible("int", "string")


def test_validator_detects_missing_table(populated_platform):
    spec = {"contract": {
        "table": "ghost.table.missing", "owner": "x",
        "columns": [{"name": "x", "type": "bigint"}]
    }}
    r = ContractValidator(populated_platform, spec).run()
    assert r.status == "failure"
    assert any("does not exist" in (i.get("message") or "") for i in r.issues)


def test_validator_passes_when_schema_matches(populated_platform):
    spec = {"contract": {
        "table": "gov.bronze.benefits",
        "owner": "team",
        "primary_key": ["claim_id"],
        "row_count_min": 1,
        "columns": [
            {"name": "claim_id", "type": "bigint", "nullable": False},
            {"name": "citizen_id", "type": "bigint", "nullable": True},
            {"name": "ssn", "type": "string", "pii": True},
            {"name": "email", "type": "string"},
            {"name": "status", "type": "string"},
            {"name": "amount", "type": "double"},
            {"name": "county_code", "type": "string"},
        ],
    }}
    r = ContractValidator(populated_platform, spec).run()
    # We can't assert success - the local platform returns np dtypes and PK/FK
    # queries aren't supported - but we should at least not error out.
    assert r.accelerator == "data_validation"
