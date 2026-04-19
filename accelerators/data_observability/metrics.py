"""Prometheus / OpenTelemetry bridge used by observability checks.

Metrics are the backbone of SLO dashboards (Grafana / Datadog / CloudWatch). Counters and
gauges are labeled by ``pipeline`` / ``table`` / ``accelerator`` so alerts fire at the right
granularity.
"""
from __future__ import annotations

import time
from typing import Any

try:
    from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, push_to_gateway
    _HAS_PROM = True
except ImportError:  # pragma: no cover
    _HAS_PROM = False


class MetricsRegistry:
    """Facade that is a no-op if prometheus_client is unavailable."""

    def __init__(self, gateway_url: str | None = None, job: str = "govdata") -> None:
        self.gateway_url = gateway_url
        self.job = job
        self.registry = CollectorRegistry() if _HAS_PROM else None
        self._metrics: dict[str, Any] = {}

    def counter(self, name: str, description: str, labels: list[str]) -> Any:
        if not _HAS_PROM:
            return _Noop()
        if name not in self._metrics:
            self._metrics[name] = Counter(name, description, labelnames=labels, registry=self.registry)
        return self._metrics[name]

    def gauge(self, name: str, description: str, labels: list[str]) -> Any:
        if not _HAS_PROM:
            return _Noop()
        if name not in self._metrics:
            self._metrics[name] = Gauge(name, description, labelnames=labels, registry=self.registry)
        return self._metrics[name]

    def histogram(self, name: str, description: str, labels: list[str], buckets=None) -> Any:
        if not _HAS_PROM:
            return _Noop()
        if name not in self._metrics:
            self._metrics[name] = Histogram(name, description, labelnames=labels, buckets=buckets or Histogram.DEFAULT_BUCKETS, registry=self.registry)
        return self._metrics[name]

    def push(self) -> None:
        if _HAS_PROM and self.gateway_url:
            push_to_gateway(self.gateway_url, job=self.job, registry=self.registry)


class _Noop:
    def labels(self, *_a, **_k):
        return self
    def inc(self, *_a, **_k): pass
    def set(self, *_a, **_k): pass
    def observe(self, *_a, **_k): pass


class Timer:
    """Context manager for step latency histograms."""

    def __init__(self, histogram, **labels):
        self.h = histogram.labels(**labels) if labels else histogram
        self.start = 0.0

    def __enter__(self):
        self.start = time.time()
        return self

    def __exit__(self, *_exc):
        self.h.observe(time.time() - self.start)
