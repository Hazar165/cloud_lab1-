resource "azurerm_cosmosdb_account" "main" {
  count               = var.enable_cosmos ? 1 : 0
  name                = "${local.name}-cosmos-${local.suffix}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  offer_type          = "Standard"
  kind                = "GlobalDocumentDB"
  minimal_tls_version = "Tls12"

  capabilities {
    name = "EnableServerless"
  }

  consistency_policy {
    consistency_level = "Session"
  }

  geo_location {
    location          = azurerm_resource_group.main.location
    failover_priority = 0
  }

  tags = local.tags
}

resource "azurerm_cosmosdb_sql_database" "telemetry" {
  count               = var.enable_cosmos ? 1 : 0
  name                = "telemetry"
  resource_group_name = azurerm_resource_group.main.name
  account_name        = azurerm_cosmosdb_account.main[0].name
}

resource "azurerm_cosmosdb_sql_container" "raw" {
  count               = var.enable_cosmos ? 1 : 0
  name                = "raw_measurements"
  resource_group_name = azurerm_resource_group.main.name
  account_name        = azurerm_cosmosdb_account.main[0].name
  database_name       = azurerm_cosmosdb_sql_database.telemetry[0].name

  partition_key_paths   = ["/sensor_id"]
  partition_key_version = 2

  default_ttl = 2592000

  indexing_policy {
    indexing_mode = "consistent"

    included_path {
      path = "/sensor_id/?"
    }
    included_path {
      path = "/measured_at/?"
    }
    excluded_path {
      path = "/*"
    }

    composite_index {
      index {
        path  = "/sensor_id"
        order = "Ascending"
      }
      index {
        path  = "/measured_at"
        order = "Descending"
      }
    }
  }
}
