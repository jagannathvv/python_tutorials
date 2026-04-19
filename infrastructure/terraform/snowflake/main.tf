# Snowflake account bootstrap for FedRAMP Moderate gov tenant.
# Pairs with: configs/platforms/snowflake.yaml
# Satisfies (partially): NIST AC-2/3/6, AU-2/12, SC-8 (TLS 1.2+), SC-28 (Tri-Secret Secure)

terraform {
  required_version = ">= 1.5.0"
  required_providers {
    snowflake = { source = "Snowflake-Labs/snowflake", version = "~> 0.95" }
  }
}

variable "env"                   { type = string }
variable "database_name"         { type = string }
variable "pipeline_role_name"    { type = string }
variable "analyst_role_name"     { type = string }
variable "steward_role_name"     { type = string }
variable "ip_allowlist"          { type = list(string) }

resource "snowflake_database" "gov" {
  name    = var.database_name
  comment = "Government data database (${var.env})"
  data_retention_time_in_days = 90
}

resource "snowflake_schema" "layers" {
  for_each  = toset(["BRONZE", "SILVER", "GOLD", "QUARANTINE", "OBSERVABILITY", "GOVERNANCE", "ACCESS", "REF"])
  database  = snowflake_database.gov.name
  name      = each.value
  is_managed = true
}

resource "snowflake_warehouse" "etl" {
  name           = "GOV_ETL_WH"
  warehouse_size = "MEDIUM"
  auto_suspend   = 60
  auto_resume    = true
  initially_suspended = true
  max_cluster_count   = 4
  min_cluster_count   = 1
  scaling_policy      = "STANDARD"
}

resource "snowflake_network_policy" "allowlist" {
  name            = "GOV_VPN_ALLOWLIST"
  allowed_ip_list = var.ip_allowlist
}

resource "snowflake_account_parameter" "mfa" {
  key   = "REQUIRE_STORAGE_INTEGRATION_FOR_STAGE_CREATION"
  value = "true"
}

# --- Roles (NIST AC-2 / AC-6) -----------------------------------------------
resource "snowflake_role" "pipeline" {
  name    = var.pipeline_role_name
  comment = "Service role for GovStudio pipelines"
}

resource "snowflake_role" "analyst" {
  name    = var.analyst_role_name
  comment = "Read-only analyst (masked PII)"
}

resource "snowflake_role" "steward" {
  name    = var.steward_role_name
  comment = "Data steward with governance privileges"
}

resource "snowflake_grant_privileges_to_role" "pipeline_db" {
  privileges = ["USAGE", "CREATE SCHEMA"]
  role_name  = snowflake_role.pipeline.name
  on_account_object {
    object_type = "DATABASE"
    object_name = snowflake_database.gov.name
  }
}

# --- Tag taxonomy for governance accelerator --------------------------------
resource "snowflake_tag" "data_classification" {
  database      = snowflake_database.gov.name
  schema        = "GOVERNANCE"
  name          = "DATA_CLASSIFICATION"
  allowed_values = ["public", "internal", "sensitive", "restricted"]
}

resource "snowflake_tag" "pii" {
  database = snowflake_database.gov.name
  schema   = "GOVERNANCE"
  name     = "PII"
  allowed_values = ["true", "false"]
}

resource "snowflake_tag" "pii_type" {
  database = snowflake_database.gov.name
  schema   = "GOVERNANCE"
  name     = "PII_TYPE"
}
