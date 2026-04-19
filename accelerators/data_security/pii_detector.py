"""PII / PHI / CUI detector.

Runs on any column set and classifies content using (a) regex patterns, (b) column-name
heuristics, and (c) checksum validation (Luhn for PAN, SSN area/group sanity). Outputs a
recommended classification tag that feeds the governance catalog and masking policies.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from accelerators.core.base import Accelerator, AcceleratorResult
from accelerators.core.platform import TableRef
from accelerators.core.registry import register


@dataclass
class Detector:
    label: str                                   # ssn, email, phone, ...
    classification: str                          # pii, phi, cui, pci
    pattern: re.Pattern[str] | None
    column_name_hints: list[str] = field(default_factory=list)
    validator: Any = None                         # callable(value) -> bool


def _luhn(s: str) -> bool:
    digits = [int(c) for c in s if c.isdigit()]
    if len(digits) < 13:
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _valid_ssn(s: str) -> bool:
    m = re.match(r"^(\d{3})-?(\d{2})-?(\d{4})$", s.strip())
    if not m:
        return False
    area, group, serial = m.groups()
    if area in {"000", "666"} or area.startswith("9"):
        return False
    if group == "00" or serial == "0000":
        return False
    return True


DETECTORS: list[Detector] = [
    Detector("ssn", "pii",
             re.compile(r"^\d{3}-?\d{2}-?\d{4}$"),
             ["ssn", "social_security", "tin"], _valid_ssn),
    Detector("email", "pii",
             re.compile(r"^[\w.+-]+@[\w-]+\.[\w.-]+$"),
             ["email", "mail"]),
    Detector("phone", "pii",
             re.compile(r"^\+?\d[\d\s\-().]{7,}$"),
             ["phone", "mobile", "cell", "telephone"]),
    Detector("credit_card", "pci",
             re.compile(r"^\d{13,19}$"),
             ["cc", "card", "pan"], _luhn),
    Detector("ip_address", "pii",
             re.compile(r"^(?:\d{1,3}\.){3}\d{1,3}$"),
             ["ip", "ipaddr"]),
    Detector("address", "pii",
             re.compile(r"^\d+\s+[A-Za-z0-9 ,.'-]+(st|street|ave|avenue|rd|road|blvd|drive|dr|ln|lane)\.?$", re.I),
             ["address", "addr", "street"]),
    Detector("dob", "pii",
             re.compile(r"^\d{4}-\d{2}-\d{2}$|^\d{2}/\d{2}/\d{4}$"),
             ["dob", "birth", "date_of_birth"]),
    Detector("passport", "pii",
             re.compile(r"^[A-Z]{1,2}\d{6,9}$"),
             ["passport"]),
    Detector("driver_license", "pii",
             re.compile(r"^[A-Z0-9]{5,14}$"),
             ["license", "dl", "drivers"]),
    Detector("mrn", "phi",
             re.compile(r"^(MRN|PT)?\d{6,10}$", re.I),
             ["mrn", "patient", "medical_record"]),
    Detector("ein", "pii",
             re.compile(r"^\d{2}-\d{7}$"),
             ["ein", "employer_id"]),
    Detector("bank_account", "pii",
             re.compile(r"^\d{8,17}$"),
             ["account_no", "account_number", "bank_account", "iban"]),
]


@dataclass
class PIIMatch:
    column: str
    label: str
    classification: str
    confidence: float
    matched_by: str    # "regex+validator" | "regex" | "column_name"
    sample_hits: int


@register("data_security_pii")
class PIIDetector(Accelerator):
    """Detect PII/PHI/CUI in a table and return recommended tags.

    Spec::

        table: gov.citizen.benefits
        sample_size: 500
        confidence_threshold: 0.6
        write_tags: true
    """

    def _run(self) -> AcceleratorResult:
        ref = TableRef.parse(self.spec["table"])
        sample_size = int(self.spec.get("sample_size", 500))
        thr = float(self.spec.get("confidence_threshold", 0.6))
        columns = self.platform.describe(ref)

        matches: list[PIIMatch] = []
        for col in columns:
            col_name = col["name"]
            name_hit = self._column_name_hit(col_name)
            sample_values = self._sample(ref, col_name, sample_size)
            regex_hit = self._regex_hit(sample_values) if sample_values else None

            if regex_hit:
                label, classification, hits, has_validator = regex_hit
                confidence = min(1.0, hits / max(len(sample_values), 1))
                if has_validator:
                    confidence = min(1.0, confidence + 0.1)
                if name_hit and name_hit[0] == label:
                    confidence = min(1.0, confidence + 0.15)
                if confidence >= thr:
                    matches.append(PIIMatch(col_name, label, classification, confidence, "regex+validator" if has_validator else "regex", hits))
            elif name_hit:
                label, classification = name_hit
                matches.append(PIIMatch(col_name, label, classification, 0.5, "column_name", 0))

        if self.spec.get("write_tags", False) and matches:
            self._write_tags(ref, matches)

        return AcceleratorResult(
            accelerator=self.name,
            status="success",
            metrics={
                "columns_scanned": len(columns),
                "pii_columns_found": len(matches),
                "classifications": sorted({m.classification for m in matches}),
            },
            artifacts={"matches": [m.__dict__ for m in matches]},
        )

    def _sample(self, ref: TableRef, column: str, n: int) -> list[str]:
        sql = f'SELECT "{column}" AS v FROM {ref.fqn} WHERE "{column}" IS NOT NULL LIMIT {n}'
        try:
            rows = self.platform.execute_sql(sql)
        except Exception:
            return []
        return [str(next(iter(r.values()))) for r in rows]

    def _regex_hit(self, values: list[str]):
        best = None
        for det in DETECTORS:
            if det.pattern is None:
                continue
            hits = 0
            for v in values:
                if det.pattern.match(v):
                    if det.validator is None or det.validator(v):
                        hits += 1
            if hits == 0:
                continue
            if best is None or hits > best[2]:
                best = (det.label, det.classification, hits, det.validator is not None)
        return best

    def _column_name_hit(self, col_name: str):
        n = col_name.lower()
        for det in DETECTORS:
            for hint in det.column_name_hints:
                if hint in n:
                    return det.label, det.classification
        return None

    def _write_tags(self, ref: TableRef, matches: list[PIIMatch]) -> None:
        col_tags: dict[str, dict[str, str]] = {}
        for m in matches:
            col_tags[m.column] = {
                "pii": "true",
                "pii_type": m.label,
                "classification": m.classification,
                "confidence": f"{m.confidence:.2f}",
            }
        self.platform.apply_tags(ref, {}, col_tags)
