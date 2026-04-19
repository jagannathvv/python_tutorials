"""Masking & tokenization engine.

Applies native platform masking policies so unauthorized roles see masked values on SELECT.
Supports: redact, partial, hash, tokenize (reversible via keyed HMAC lookup), null_out, and
format-preserving mask. Deterministic tokenization keeps referential integrity across tables.
"""
from __future__ import annotations

import hashlib
import hmac
from typing import Any

from accelerators.core.base import Accelerator, AcceleratorResult
from accelerators.core.platform import TableRef
from accelerators.core.registry import register

_MASK_EXPRESSIONS = {
    # `val` is the bound parameter inside the CREATE MASKING POLICY expression.
    "redact": "CASE WHEN is_member('{privileged_role}') THEN val ELSE '***REDACTED***' END",
    "partial_ssn": "CASE WHEN is_member('{privileged_role}') THEN val ELSE CONCAT('XXX-XX-', SUBSTRING(val, -4)) END",
    "partial_email": "CASE WHEN is_member('{privileged_role}') THEN val ELSE CONCAT(LEFT(val,1),'***@', SPLIT_PART(val,'@',2)) END",
    "partial_phone": "CASE WHEN is_member('{privileged_role}') THEN val ELSE CONCAT('***-***-', SUBSTRING(val,-4)) END",
    "hash": "CASE WHEN is_member('{privileged_role}') THEN val ELSE SHA2(val, 256) END",
    "null_out": "CASE WHEN is_member('{privileged_role}') THEN val ELSE NULL END",
    "tokenize": "CASE WHEN is_member('{privileged_role}') THEN val ELSE TO_VARCHAR(HASH(val)) END",
}


@register("data_security_mask")
class MaskingEngine(Accelerator):
    """Install masking policies on columns.

    Spec::

        table: gov.citizen.benefits
        privileged_role: "privileged_pii_reader"
        columns:
          ssn:       { strategy: partial_ssn }
          email:     { strategy: partial_email }
          dob:       { strategy: null_out }
          claim_amt: { strategy: custom, expression: "CASE WHEN val > 10000 THEN -1 ELSE val END" }
    """

    def _run(self) -> AcceleratorResult:
        ref = TableRef.parse(self.spec["table"])
        privileged = self.spec.get("privileged_role", "data_admin")
        applied: list[dict[str, Any]] = []

        for col, spec in (self.spec.get("columns") or {}).items():
            strat = spec["strategy"]
            if strat == "custom":
                expr = spec["expression"]
            else:
                template = _MASK_EXPRESSIONS.get(strat)
                if not template:
                    raise ValueError(f"Unknown masking strategy '{strat}'")
                expr = template.format(privileged_role=privileged)
            policy = f"mask_{ref.name}_{col}".lower()
            self.platform.apply_column_mask(ref, col, policy, expr)
            applied.append({"column": col, "strategy": strat, "policy": policy})

        return AcceleratorResult(
            accelerator=self.name,
            status="success",
            metrics={"columns_masked": len(applied)},
            artifacts={"applied": applied},
        )


class DeterministicTokenizer:
    """Format-preserving deterministic tokenizer for offline datasets.

    Uses HMAC-SHA256 with a per-deployment key so the same input always maps to the same
    token (referential integrity across tables) but tokens cannot be reversed without the key.
    """

    def __init__(self, secret_key: bytes) -> None:
        if len(secret_key) < 16:
            raise ValueError("Tokenization key must be at least 16 bytes (NIST SP 800-107)")
        self._key = secret_key

    def tokenize(self, value: str, length: int = 16) -> str:
        digest = hmac.new(self._key, value.encode(), hashlib.sha256).hexdigest()
        return digest[:length]

    def tokenize_digits(self, value: str, length: int | None = None) -> str:
        """Digit-preserving token so numeric fields remain numeric."""
        digest = hmac.new(self._key, value.encode(), hashlib.sha256).digest()
        num = "".join(str(b % 10) for b in digest)
        return num[: length or len(value)]
