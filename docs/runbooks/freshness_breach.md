# Runbook: Freshness SLO Breach

**Trigger**: `data_observability` emits indicator `freshness` with status `breach`.

## Quick diagnosis

1. Open the Slack/Teams alert - note `table_fqn`, `age_min`, `SLO`.
2. Inspect run history: `SELECT * FROM gov_prod.observability.slo_history WHERE table_fqn = ?
   ORDER BY captured_at DESC LIMIT 20;`
3. Check the most recent ingestion run: `govstudio run --manifest ... --dry-run` to see DAG,
   then fetch the latest `run_report.json` from the evidence bucket.

## Likely causes

| Signal | Cause | Fix |
|---|---|---|
| `ingest_*` step `failure` | Upstream source outage | Wait + retry with `--retry 3` |
| `ingest_*` step `success` but age high | CDC HWM stuck | Re-run with `--reset-hwm` |
| All steps `success`, age ok in silver but high in gold | SCD merge lag | Check cluster size; scale warehouse |
| No runs in history | Scheduler disabled | Check Databricks Job / Snowflake Task status |

## Escalation

After 2 consecutive failed retries, escalate to the data platform on-call and the business
owner listed in the asset's `owner` tag.
