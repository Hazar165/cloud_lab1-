resource "random_password" "api_key" {
  length  = 40
  special = false
}

resource "azurerm_log_analytics_workspace" "main" {
  name                = "${local.name}-logs"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  sku                 = "PerGB2018"
  retention_in_days   = 30
  daily_quota_gb      = 1
  tags                = local.tags
}

resource "azurerm_application_insights" "main" {
  name                = "${local.name}-appi"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  workspace_id        = azurerm_log_analytics_workspace.main.id
  application_type    = "other"
  tags                = local.tags
}

resource "azurerm_service_plan" "functions" {
  name                = "${local.name}-plan"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  os_type             = "Linux"
  sku_name            = "FC1"
  tags                = local.tags
}

resource "azurerm_function_app_flex_consumption" "main" {
  name                = "${local.name}-func-${local.suffix}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  service_plan_id     = azurerm_service_plan.functions.id
  https_only          = true

  storage_container_type      = "blobContainer"
  storage_container_endpoint  = "${azurerm_storage_account.main.primary_blob_endpoint}${azurerm_storage_container.deployments.name}"
  storage_authentication_type = "StorageAccountConnectionString"
  storage_access_key          = azurerm_storage_account.main.primary_access_key

  runtime_name           = "python"
  runtime_version        = "3.12"
  maximum_instance_count = var.function_max_instances
  instance_memory_in_mb  = 2048

  site_config {
    application_insights_connection_string = azurerm_application_insights.main.connection_string
    minimum_tls_version                    = "1.2"
  }

  app_settings = {
    INGEST_API_KEY        = random_password.api_key.result
    SERVICEBUS_CONNECTION = azurerm_servicebus_queue_authorization_rule.functions.primary_connection_string
    SERVICEBUS_QUEUE      = azurerm_servicebus_queue.measurements.name
    PG_DSN                = local.pg_dsn
    PG_POOL_MAX           = tostring(var.pg_pool_max)
    COSMOS_ENDPOINT       = var.enable_cosmos ? azurerm_cosmosdb_account.main[0].endpoint : ""
    COSMOS_KEY            = var.enable_cosmos ? azurerm_cosmosdb_account.main[0].primary_key : ""
    COSMOS_DATABASE       = "telemetry"
    COSMOS_CONTAINER      = "raw_measurements"
    BLOB_ACCOUNT_NAME     = azurerm_storage_account.main.name
    BLOB_ACCOUNT_KEY      = azurerm_storage_account.main.primary_access_key
    BLOB_CONTAINER        = azurerm_storage_container.images.name
    SAS_TTL_MINUTES       = "10"
  }

  tags = local.tags
}

locals {
  functions_dir = abspath("${path.module}/../functions")
  functions_hash = sha256(join("", [
    for f in sort(fileset(local.functions_dir, "**")) :
    filesha256("${local.functions_dir}/${f}")
    if !startswith(f, "tests/") && !strcontains(f, "__pycache__") && !startswith(f, ".python_packages/") && !startswith(f, "local.settings")
  ]))
}

resource "terraform_data" "functions_code" {
  triggers_replace = [
    local.functions_hash,
    azurerm_function_app_flex_consumption.main.id,
  ]

  provisioner "local-exec" {
    command = "${abspath(path.module)}/../scripts/deploy_functions.sh ${azurerm_resource_group.main.name} ${azurerm_function_app_flex_consumption.main.name}"
  }
}
