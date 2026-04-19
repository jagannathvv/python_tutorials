"""Automatic PII redaction in structured logs - NIST AU-3."""
from __future__ import annotations

from accelerators.core.logger import _redact


def _run(event):
    return _redact(None, None, event)


def test_ssn_is_redacted():
    out = _run({"msg": "user has ssn 123-45-6789 on file"})
    assert "123-45-6789" not in out["msg"]
    assert "[REDACTED-SSN]" in out["msg"]


def test_email_is_redacted():
    out = _run({"msg": "contact jane.doe@gov.example"})
    assert "jane.doe@gov.example" not in out["msg"]
    assert "[REDACTED-EMAIL]" in out["msg"]


def test_secret_key_is_redacted():
    out = _run({"msg": "password=hunter2"})
    assert "hunter2" not in out["msg"]
