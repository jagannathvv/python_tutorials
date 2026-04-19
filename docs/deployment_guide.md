# Deployment Guide

Goal: from zero to a running, FedRAMP-aligned pipeline on a customer tenant in **one day**.

## Prerequisites

- Databricks workspace on AWS GovCloud / Azure Gov (or Snowflake on AWS GovCloud)
- IAM/SPN with workspace admin + KMS key policy
- Private Link VPC/VNet & subnets
- Central IdP (Okta / Entra ID) with SCIM to the platform

## 1. Provision platform (30-45 min)

```bash
cd infrastructure/terraform/databricks  # or snowflake
terraform init -backend-config=backend.tfvars
terraform apply -var-file=env/prod.tfvars
```

Artifacts: UC catalog + schemas (bronze/silver/gold/quarantine/observability/governance),
audit log delivery to S3, CMK on workspace, role groups (`gov_engineer`, `gov_analyst`,
`gov_steward`, `pii_reader`).

## 2. Deploy the suite (10 min)

- **Via wheel** (recommended for Databricks jobs):
  ```bash
  python -m build
  databricks libraries install --cluster-id <id> --whl dist/govdata_accelerators-*.whl
  ```
- **Via container** (for ECS/EKS/AKS operators or a sidecar to Airflow):
  ```bash
  docker build -f infrastructure/docker/Dockerfile -t govstudio:1.0 .
  ```

## 3. Register secrets (5 min)

Use Databricks Secret Scopes or Snowflake external secret managers. Reference in YAML as
`${secret:scope/key}`. Never paste secrets into manifests.

## 4. Commit manifests

```
configs/
  platforms/{databricks,snowflake}.yaml
  pipelines/<your_pipeline>.yaml
  compliance/nist_800_53_r5.yaml
```

Everything is GitOps - PRs trigger the CI workflow (`.github/workflows/ci.yml`) that runs
ruff + mypy + pytest + bandit + tfsec.

## 5. First run

```bash
govstudio run --manifest configs/pipelines/citizen_services_pipeline.yaml \
              --platform databricks --env prod --output ./run_report.json
```

Exit code 0 on success, 1 on any failure step. Run report is machine-readable JSON suitable
for an audit evidence bucket.

## 6. Schedule

| Scheduler | How |
|---|---|
| Databricks Jobs | `databricks jobs create` with `wheel_task` pointing to `studio.cli:app` |
| Snowflake Tasks | `CREATE TASK ... AS CALL govdata_stage.run_pipeline('...')` |
| Airflow | `BashOperator("govstudio run -m ...")` or a custom `GovStudioOperator` |
| Argo Workflows | Container template using the hardened image |

## 7. Operations

- Prometheus pushgateway target: set `PROMETHEUS_PUSHGATEWAY`
- OpenLineage endpoint: set `OPENLINEAGE_URL`
- Runbooks live in `docs/runbooks/` (freshness breach, DQ failure, pipeline stall)
