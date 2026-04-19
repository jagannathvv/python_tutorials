# Databricks workspace + Unity Catalog bootstrap for FedRAMP Moderate/High deployments.
# This is the deployable baseline a gov tenant starts from; accelerators run on top.
#
# Pairs with: configs/platforms/databricks.yaml
# Satisfies (partially): NIST SC-8 (TLS), SC-28 (CMK), AC-2/3 (UC grants), AU-2/12 (audit logs)

terraform {
  required_version = ">= 1.5.0"
  required_providers {
    databricks = { source = "databricks/databricks", version = "~> 1.45" }
    aws        = { source = "hashicorp/aws",        version = "~> 5.0"  }
  }
  backend "s3" {
    # Remote state encrypted with KMS in a segregated gov tenant bucket
    bucket         = "govdata-tfstate"
    key            = "databricks/terraform.tfstate"
    region         = "us-gov-west-1"
    dynamodb_table = "govdata-tfstate-lock"
    encrypt        = true
    kms_key_id     = "alias/govdata-tfstate"
  }
}

variable "env"                { type = string }
variable "catalog_name"       { type = string }
variable "admin_group"        { type = string }
variable "cmk_arn"            { type = string }
variable "vpc_id"             { type = string }
variable "private_subnet_ids" { type = list(string) }

provider "databricks" {
  host = var.databricks_host
}

# --- Unity Catalog -----------------------------------------------------------
resource "databricks_catalog" "gov" {
  name    = var.catalog_name
  comment = "Government data catalog (${var.env})"
  properties = {
    classification = "sensitive"
    compliance     = "fedramp_moderate"
    owner          = var.admin_group
  }
  isolation_mode = "ISOLATED"
  storage_root   = "s3://govdata-${var.env}/uc-root/"
}

resource "databricks_schema" "layers" {
  for_each     = toset(["bronze", "silver", "gold", "quarantine", "observability", "governance"])
  catalog_name = databricks_catalog.gov.name
  name         = each.value
  comment      = "Medallion layer: ${each.value}"
}

# --- Tag taxonomy for governance accelerator --------------------------------
resource "databricks_catalog_workspace_binding" "gov" {
  catalog_name = databricks_catalog.gov.name
  workspace_id = var.workspace_id
  binding_type = "BINDING_TYPE_READ_WRITE"
}

# --- Least-privilege groups & grants ----------------------------------------
resource "databricks_group" "roles" {
  for_each     = toset(["gov_admin", "gov_engineer", "gov_analyst", "gov_steward", "pii_reader"])
  display_name = each.value
}

resource "databricks_grants" "catalog" {
  catalog = databricks_catalog.gov.name
  grant {
    principal  = "gov_admin"
    privileges = ["ALL_PRIVILEGES"]
  }
  grant {
    principal  = "gov_engineer"
    privileges = ["USE_CATALOG", "CREATE_SCHEMA"]
  }
  grant {
    principal  = "gov_analyst"
    privileges = ["USE_CATALOG"]
  }
}

# --- Audit log delivery (NIST AU-2, AU-12) ----------------------------------
resource "databricks_mws_log_delivery" "audit" {
  account_id              = var.databricks_account_id
  credentials_id          = var.credentials_id
  storage_configuration_id = var.storage_configuration_id
  config_name             = "gov-audit-${var.env}"
  log_type                = "AUDIT_LOGS"
  output_format           = "JSON"
  delivery_path_prefix    = "audit/"
}

# --- Encryption (SC-28) ------------------------------------------------------
resource "databricks_mws_customer_managed_keys" "workspace" {
  account_id = var.databricks_account_id
  aws_key_info {
    key_arn   = var.cmk_arn
    key_alias = "govdata/${var.env}"
  }
  use_cases = ["MANAGED_SERVICES", "STORAGE"]
}

variable "databricks_host"          { type = string }
variable "databricks_account_id"    { type = string }
variable "workspace_id"             { type = string }
variable "credentials_id"           { type = string }
variable "storage_configuration_id" { type = string }
