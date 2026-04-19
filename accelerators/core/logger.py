"""Structured JSON logging with automatic PII redaction & correlation IDs.

All accelerators log through ``get_logger(name)``. Output is line-delimited JSON so it plugs
into Splunk/Datadog/CloudWatch/Sentinel without extra parsers. Required for NIST 800-53 AU-2,
AU-3, AU-12 (auditable events, content, generation).
"""
from __future__ import annotations

import logging
import os
import re
import sys
import uuid
from contextvars import ContextVar
from typing import Any

import structlog

_CORRELATION_ID: ContextVar[str] = ContextVar("correlation_id", default="")

# Patterns are conservative; the security framework owns full PII detection.
_REDACTION_PATTERNS = [
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED-SSN]"),
    (re.compile(r"\b\d{16}\b"), "[REDACTED-CC]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[REDACTED-EMAIL]"),
    (re.compile(r"(?i)(password|passwd|secret|token|api[_-]?key)\s*[=:]\s*\S+"),
     r"\1=[REDACTED]"),
]


def _redact(_logger, _name, event_dict):
    for key, value in list(event_dict.items()):
        if isinstance(value, str):
            redacted = value
            for pattern, repl in _REDACTION_PATTERNS:
                redacted = pattern.sub(repl, redacted)
            event_dict[key] = redacted
    return event_dict


def _add_correlation_id(_logger, _name, event_dict):
    cid = _CORRELATION_ID.get() or event_dict.get("correlation_id", "")
    if cid:
        event_dict["correlation_id"] = cid
    return event_dict


def _add_service_fields(_logger, _name, event_dict):
    event_dict.setdefault("service", os.environ.get("GOVDATA_SERVICE", "govdata"))
    event_dict.setdefault("env", os.environ.get("GOVDATA_ENV", "dev"))
    return event_dict


def configure_logging(level: str | int = "INFO") -> None:
    """Idempotent logger setup. Call once at process start."""
    log_level = getattr(logging, level) if isinstance(level, str) else level
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=log_level,
        force=True,
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _add_correlation_id,
            _add_service_fields,
            _redact,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(log_level),
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> Any:
    """Return a bound structured logger."""
    if not structlog.is_configured():
        configure_logging(os.environ.get("GOVDATA_LOG_LEVEL", "INFO"))
    return structlog.get_logger(name)


def new_correlation_id() -> str:
    cid = str(uuid.uuid4())
    _CORRELATION_ID.set(cid)
    return cid


def set_correlation_id(cid: str) -> None:
    _CORRELATION_ID.set(cid)
