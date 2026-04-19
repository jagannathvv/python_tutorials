# Roles & Responsibilities

Canonical role definitions for ATO / SSP Attachment 10.

| Role | Scope | Authoritative privileges | Who |
|---|---|---|---|
| `gov_admin` | Catalog-wide | ALL_PRIVILEGES; CMK rotation; log delivery | Agency cloud platform team |
| `gov_engineer` | Schema (bronze/silver/gold) | USE_CATALOG, CREATE_SCHEMA, MODIFY on own domain | Data engineers |
| `gov_analyst` | Schema (gold) | USE_CATALOG, SELECT on *masked* views | Analysts, BI users |
| `gov_steward` | Domain | SELECT, MODIFY, APPLY TAG, MANAGE on assigned domain | Data stewards per business area |
| `pii_reader` | Asset-scoped | View unmasked PII; auditable, just-in-time access | Privileged case workers |

## Separation of duties

- **Engineer ≠ Reviewer**: deployment requires PR approval by a different engineer.
- **Steward ≠ PII Reader**: tagging authority is separate from PII read authority.
- **Admin ≠ Pipeline Service Principal**: pipelines run as a distinct SPN with narrow grants.

## Review cadence

- Quarterly: `govstudio rbac audit --env prod` diffs desired vs. actual grants.
- Annually: steward attestation via `data_governance` manifest PR.
