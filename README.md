# GovData Accelerator Suite

**Production-ready, pluggable data & analytics accelerators for Government & Public Sector clients.**

Eight Lego-block frameworks that snap into a single **Data Engineering Studio** and deploy on
modern data platforms (Databricks, Snowflake). Built for FedRAMP Moderate / High baselines,
NIST 800-53 Rev 5 controls, CJIS, HIPAA and StateRAMP alignment.

```
┌──────────────────────────────────────────────────────────────────────────┐
│                      DATA ENGINEERING STUDIO (govstudio)                  │
│   pipeline builder · orchestrator · CLI · config-driven manifests         │
└──────────────────────────────────────────────────────────────────────────┘
        │        │         │         │         │        │         │
     ┌──▼──┐  ┌──▼──┐   ┌──▼──┐   ┌──▼──┐   ┌──▼──┐  ┌──▼──┐   ┌──▼──┐
     │PROF │  │ DQ  │   │INGST│   │VALDN│   │GOVRN│  │OBSVR│   │WHSE │
     └─────┘  └─────┘   └─────┘   └─────┘   └─────┘  └─────┘   └─────┘
                                                        │
                                                     ┌──▼──┐
                                                     │ SEC │  (PII/mask/rbac/crypto)
                                                     └─────┘
   ┌────────────── Platform Abstraction Layer (PAL) ──────────────┐
   │   databricks_platform    │    snowflake_platform   │  local  │
   └──────────────────────────────────────────────────────────────┘
```

## Frameworks (`accelerators/`)

| Module | Purpose | Key artifacts |
|---|---|---|
| `data_profiling` | Automated column-level profile, cardinality, drift | `Profiler`, HTML/JSON report |
| `data_quality` | Declarative rule engine (YAML) with quarantine & scoring | `RuleEngine`, 20+ built-in rules |
| `data_ingestion` | Source connectors, CDC, Auto-Loader/Snowpipe abstractions | `Ingestor`, S3/ADLS/GCS/DB/API |
| `data_validation` | Schema contracts, referential & cross-system checks | `ContractValidator` |
| `data_governance` | Catalog sync (Unity/Horizon), lineage, tag policies | `GovernanceAgent`, OpenLineage |
| `data_observability` | Freshness, volume, schema-drift SLOs, alerting | `Observer`, Prometheus/OTel |
| `data_warehouse` | Medallion layers, SCD 1/2/6, dimensional modeling | `SCDProcessor`, `DimensionBuilder` |
| `data_security` | PII detection, masking, tokenization, RBAC/ABAC, KMS | `PIIDetector`, `MaskingEngine` |

## Quick start

```bash
pip install -e .

# Render and run a pipeline manifest (Databricks or Snowflake)
govstudio run --manifest configs/pipelines/citizen_services_pipeline.yaml \
              --platform databricks --env prod

# Profile any table
govstudio profile --table citizen.benefits_claims --platform snowflake

# Apply DQ rules + quarantine
govstudio quality --rules configs/quality/benefits_rules.yaml
```

## Why this exists

Public-sector data modernization programs repeatedly rebuild the same eight capabilities. This
suite collapses weeks of greenfield effort into a **day-zero deploy** — pick the frameworks you
need, wire them in `govstudio.yaml`, and ship with FedRAMP-aligned controls already satisfied.

See `docs/architecture.md` for design, `docs/deployment_guide.md` for platform rollout, and
`docs/compliance/` for NIST 800-53 and FedRAMP control mappings.
