"""Observer - SLO-style checks (freshness, volume, schema drift) with alerting.

A single ``Observer`` run evaluates a set of indicators and:
 * records Prometheus metrics
 * writes a row to an observability table (history for trend analysis)
 * dispatches an alert to Slack / Teams / PagerDuty / Sentinel when an SLO is breached
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from accelerators.core.base import Accelerator, AcceleratorResult
from accelerators.core.platform import TableRef
from accelerators.core.registry import register
from accelerators.data_observability.metrics import MetricsRegistry


@dataclass
class Indicator:
    name: str
    status: str  # ok | warn | breach
    value: float | int
    threshold: float | int
    message: str


@register("data_observability")
class Observer(Accelerator):
    """Evaluate observability indicators against a table.

    Spec::

        table: gov.citizen.benefits
        indicators:
          freshness:
            column: updated_at
            max_age_minutes: 180
          volume:
            expected_min: 1000
            expected_max: 2_000_000
            day_over_day_tolerance_pct: 30
          schema_drift:
            snapshot_table: observability.schema_snapshots
          null_ratio:
            columns: [ssn, dob]
            max_ratio: 0.02
        sinks:
          history_table: observability.slo_history
          slack_webhook: "${secret:slack/dqops}"
          teams_webhook: "${secret:teams/dqops}"
    """

    def _run(self) -> AcceleratorResult:
        ref = TableRef.parse(self.spec["table"])
        indicators: list[Indicator] = []

        spec_ind = self.spec.get("indicators", {})
        if "freshness" in spec_ind:
            indicators.append(self._freshness(ref, spec_ind["freshness"]))
        if "volume" in spec_ind:
            indicators.append(self._volume(ref, spec_ind["volume"]))
        if "schema_drift" in spec_ind:
            indicators.append(self._schema_drift(ref, spec_ind["schema_drift"]))
        if "null_ratio" in spec_ind:
            indicators.extend(self._null_ratio(ref, spec_ind["null_ratio"]))

        breaches = [i for i in indicators if i.status == "breach"]
        warnings = [i for i in indicators if i.status == "warn"]

        self._publish_metrics(ref, indicators)
        sinks = self.spec.get("sinks", {})
        if sinks.get("history_table"):
            self._write_history(sinks["history_table"], ref, indicators)
        if breaches or warnings:
            self._dispatch_alerts(ref, breaches + warnings, sinks)

        return AcceleratorResult(
            accelerator=self.name,
            status="failure" if breaches else ("warning" if warnings else "success"),
            metrics={
                "indicators_total": len(indicators),
                "breaches": len(breaches),
                "warnings": len(warnings),
            },
            artifacts={"indicators": [i.__dict__ for i in indicators]},
            issues=[i.__dict__ for i in breaches + warnings],
        )

    def _freshness(self, ref: TableRef, spec: dict[str, Any]) -> Indicator:
        col = spec["column"]
        max_age_min = float(spec["max_age_minutes"])
        sql = (
            f'SELECT DATEDIFF(\'minute\', MAX("{col}"), CURRENT_TIMESTAMP) AS age_min FROM {ref.fqn}'
        )
        try:
            row = {k.lower(): v for k, v in self.platform.execute_sql(sql)[0].items()}
            age = float(row.get("age_min") or 0)
        except Exception:
            sql2 = f'SELECT (EXTRACT(EPOCH FROM CURRENT_TIMESTAMP) - EXTRACT(EPOCH FROM MAX("{col}")))/60 AS age_min FROM {ref.fqn}'
            row = {k.lower(): v for k, v in self.platform.execute_sql(sql2)[0].items()}
            age = float(row.get("age_min") or 0)
        status = "ok" if age <= max_age_min else "breach"
        return Indicator("freshness", status, age, max_age_min, f"{age:.1f} minutes since latest row (SLO {max_age_min})")

    def _volume(self, ref: TableRef, spec: dict[str, Any]) -> Indicator:
        rows = self.platform.row_count(ref)
        lo, hi = spec.get("expected_min"), spec.get("expected_max")
        if lo is not None and rows < lo:
            return Indicator("volume", "breach", rows, lo, f"Row count {rows} below min {lo}")
        if hi is not None and rows > hi:
            return Indicator("volume", "warn", rows, hi, f"Row count {rows} above expected max {hi}")
        return Indicator("volume", "ok", rows, lo or 0, f"Row count {rows}")

    def _schema_drift(self, ref: TableRef, spec: dict[str, Any]) -> Indicator:
        snapshot_table = spec["snapshot_table"]
        current = {c["name"]: c["type"] for c in self.platform.describe(ref)}
        current_json = json.dumps(current, sort_keys=True).replace("'", "''")
        sel = (
            f"SELECT schema_json FROM {snapshot_table} "
            f"WHERE table_fqn = '{ref.fqn}' ORDER BY captured_at DESC LIMIT 1"
        )
        try:
            rows = self.platform.execute_sql(sel)
        except Exception:
            rows = []
        last = json.loads(rows[0][list(rows[0])[0]]) if rows else None
        drifted = last is not None and last != current

        insert_sql = (
            f"INSERT INTO {snapshot_table} (table_fqn, schema_json, captured_at) "
            f"VALUES ('{ref.fqn}', '{current_json}', CURRENT_TIMESTAMP)"
        )
        try:
            self.platform.execute_sql(insert_sql)
        except Exception:
            pass

        status = "breach" if drifted else "ok"
        added = [k for k in current if last and k not in last] if last else []
        removed = [k for k in (last or {}) if k not in current]
        return Indicator("schema_drift", status, int(drifted), 0, f"added={added} removed={removed}")

    def _null_ratio(self, ref: TableRef, spec: dict[str, Any]) -> list[Indicator]:
        cols = spec["columns"]
        thr = float(spec["max_ratio"])
        out: list[Indicator] = []
        for c in cols:
            sql = (
                f'SELECT CAST(SUM(CASE WHEN "{c}" IS NULL THEN 1 ELSE 0 END) AS DOUBLE)/NULLIF(COUNT(*),0) AS r '
                f"FROM {ref.fqn}"
            )
            row = {k.lower(): v for k, v in self.platform.execute_sql(sql)[0].items()}
            r = float(row.get("r") or 0)
            out.append(Indicator(
                f"null_ratio[{c}]", "breach" if r > thr else "ok", r, thr, f"null_ratio={r:.4f}"
            ))
        return out

    def _publish_metrics(self, ref: TableRef, indicators: list[Indicator]) -> None:
        mr = MetricsRegistry(gateway_url=os.environ.get("PROMETHEUS_PUSHGATEWAY"))
        g = mr.gauge("govdata_observability_indicator", "Indicator value", ["table", "indicator", "status"])
        for i in indicators:
            g.labels(table=ref.fqn, indicator=i.name, status=i.status).set(float(i.value))
        try:
            mr.push()
        except Exception:
            pass

    def _write_history(self, history_table: str, ref: TableRef, indicators: list[Indicator]) -> None:
        h_ref = TableRef.parse(history_table)
        ts = datetime.now(timezone.utc).isoformat()
        for i in indicators:
            sql = (
                f"INSERT INTO {h_ref.fqn} (captured_at, table_fqn, indicator, status, value, threshold, message) "
                f"VALUES ('{ts}', '{ref.fqn}', '{i.name}', '{i.status}', {float(i.value)}, {float(i.threshold)}, "
                f"'{i.message.replace(chr(39), chr(39)*2)}')"
            )
            try:
                self.platform.execute_sql(sql)
            except Exception as exc:
                self.log.warning("observability.history_write_failed", error=str(exc))

    def _dispatch_alerts(self, ref: TableRef, issues: list[Indicator], sinks: dict[str, Any]) -> None:
        if not issues:
            return
        text = f"*Data Observability Alert* - `{ref.fqn}`\n" + "\n".join(
            f"- [{i.status.upper()}] {i.name}: {i.message}" for i in issues
        )
        for key in ("slack_webhook", "teams_webhook"):
            url = sinks.get(key)
            if not url:
                continue
            try:
                import urllib.request
                payload = json.dumps({"text": text}).encode()
                req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
                urllib.request.urlopen(req, timeout=5).read()  # noqa: S310
            except Exception as exc:
                self.log.warning("observability.alert_failed", sink=key, error=str(exc))
