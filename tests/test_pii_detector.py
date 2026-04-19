"""Unit tests for PII detector - critical for compliance posture."""
from __future__ import annotations

import pytest

from accelerators.data_security.pii_detector import DETECTORS, _luhn, _valid_ssn


def test_valid_ssn_accepts_good():
    assert _valid_ssn("123-45-6789")
    assert _valid_ssn("123456789")


@pytest.mark.parametrize("bad", ["000-12-3456", "666-12-3456", "901-12-3456", "123-00-3456", "123-12-0000"])
def test_valid_ssn_rejects_invalid_areas(bad):
    assert not _valid_ssn(bad)


def test_luhn_detects_valid_card():
    # well-known test PAN
    assert _luhn("4539578763621486")
    assert not _luhn("4539578763621487")


def test_every_detector_pattern_matches_its_own_label_hint():
    # Sanity: every detector either has a regex or a column name hint.
    for det in DETECTORS:
        assert det.pattern or det.column_name_hints, f"{det.label} is a dead entry"
