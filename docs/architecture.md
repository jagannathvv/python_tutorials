# Architecture

## Design principles

1. **Lego blocks, not a framework** - each accelerator is independently usable; the studio is
   optional. Client programs can adopt one today and four more next quarter.
2. **Config over code** - every run is a YAML manifest in git. CI validates DAGs before ATO.
3. **Platform-neutral accelerators** - accelerators only depend on `accelerators.core.platform.Platform`.
   Databricks and Snowflake are interchangeable; a local pandas engine exists for unit tests.
4. **Compliance as default** - PII classification, masking, RBAC reconciliation, audit logging
   and lineage are always-on. Operators opt out, not in.
5. **Observable by construction** - every step emits structured logs, Prometheus metrics and
   OpenLineage events with a single `correlation_id`.

## Layers

```
Manifest (YAML) ─┐
                 │
                 ▼
      ┌──────────────────┐      ┌────────────────────┐
      │  Pipeline model  │─────▶│  Orchestrator       │
      └──────────────────┘      └────────┬───────────┘
                                         │ Accelerator.run()
                                         ▼
                         ┌───────────────────────────────┐
                         │        Accelerators (8)        │
                         │  profiling · quality · ingest  │
                         │  validation · governance · obs │
                         │  warehouse · security          │
                         └──────────┬────────────────────┘
                                    │ Platform contract
                                    ▼
                         ┌───────────────────────────────┐
                         │     Platform Abstraction       │
                         │  databricks · snowflake · loc  │
                         └───────────────────────────────┘
```

## Extending

- **New framework**: drop a module under `accelerators/<name>/`, subclass `Accelerator`,
  decorate with `@register("name")`. The studio picks it up automatically.
- **New platform**: subclass `Platform`, register with `PlatformFactory`. Every existing
  accelerator runs on it unchanged.
- **New connector**: add to `accelerators/data_ingestion/connectors.py` and to `_CONNECTORS`.

## Data flow (citizen services reference pipeline)

```
operational DB ──▶ ingest (bronze, merge, CDC)
                        │
                        ├─▶ profile ─▶ json/html reports
                        ├─▶ detect_pii ─▶ mask policies
                        └─▶ validate contract
                                │
                            quality rules ──▶ quarantine
                                │
                        governance tagging + row filters
                                │
                        SCD2 ──▶ silver ──▶ dim + fact (gold)
                                │
                        observability SLOs ──▶ Slack/Teams/Prom
```

## Non-functional targets

| Concern | Target |
|---|---|
| Pipeline cold start | < 30s (warm warehouse) |
| Profiler on 1B-row table | < 15 min (pushdown SQL) |
| DQ rule evaluation | < 5 min for 50 rules on 100M rows |
| RPO / RTO | 15 min / 4 h (medallion layers replayable) |
| Throughput | 10k+ events/s via Auto Loader / Snowpipe |
