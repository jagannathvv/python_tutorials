# FedRAMP Alignment

The suite is designed to plug into a FedRAMP Moderate authorization boundary. Where the
accelerators directly implement a control, the mapping is listed in
[configs/compliance/nist_800_53_r5.yaml](../../configs/compliance/nist_800_53_r5.yaml).

## Inherited vs. Customer-Responsible controls

Databricks (US Gov), Snowflake (GovCloud), AWS GovCloud and Azure Government provide a
significant inheritance set (physical, environmental, platform hardening). This suite adds:

| Responsibility | Implementation |
|---|---|
| AC-2 / AC-3 / AC-6 | `data_security_rbac` role model + `data_governance` row filters/masks |
| AU-2 / AU-3 / AU-12 | Structured JSON logs, OpenLineage events, run report JSON |
| CM-6 | Git-tracked YAML manifests; CI gate forces review |
| IA-5 | `${secret:...}` / `${env:...}` indirection; no credentials in repo |
| SC-8 | TLS-only platform configs, OCSP fail-closed (Snowflake), private link |
| SC-12 / SC-13 / SC-28 | `data_security.encryption` (AES-256-GCM, CMK envelope), platform CMK |
| SI-4 | `data_observability.observer` indicators + alert sinks |
| SI-10 | `data_validation.contract` + `data_quality.engine` |
| SI-19 | `data_security.masking` + deterministic tokenization |

## ATO Package Inputs

- **SSP Attachment 10 (Rules of Behavior)** - see `docs/governance/roles_and_responsibilities.md`
- **SSP Appendix M (Integrated Inventory Workbook)** - `infrastructure/terraform/*` state export
- **Control Implementation Summary (CIS)** - auto-render from `configs/compliance/nist_800_53_r5.yaml`
  (`govstudio compliance render --format cis`)
- **Incident Response Plan** - `docs/runbooks/incident_response.md`
- **Continuous Monitoring Plan** - `data_observability` + `lineage` artifacts

## 3PAO-ready evidence

Every pipeline run emits:

1. `run_report.json` - step-by-step outcome with inputs, metrics, and duration
2. JSON audit log (stdout, forwarded to SIEM) with correlation IDs
3. OpenLineage events (Marquez / Purview)
4. DQ scorecard + quarantine counts
5. Governance apply manifest snapshot (for RBAC diff reviews)

These feed directly into the FedRAMP Continuous Monitoring deliverables and the annual
assessment.
