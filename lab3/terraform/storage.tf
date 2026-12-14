resource "azurerm_storage_account" "main" {
  name                            = "${local.name}st${local.suffix}"
  resource_group_name             = azurerm_resource_group.main.name
  location                        = azurerm_resource_group.main.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  min_tls_version                 = "TLS1_2"
  https_traffic_only_enabled      = true
  allow_nested_items_to_be_public = false
  shared_access_key_enabled       = true
  tags                            = local.tags
}

resource "azurerm_storage_container" "deployments" {
  name                  = "function-deployments"
  storage_account_id    = azurerm_storage_account.main.id
  container_access_type = "private"
}

resource "azurerm_storage_container" "images" {
  name                  = "camera-images"
  storage_account_id    = azurerm_storage_account.main.id
  container_access_type = "private"
}

resource "azurerm_storage_management_policy" "images" {
  storage_account_id = azurerm_storage_account.main.id

  rule {
    name    = "expire-camera-images"
    enabled = true
    filters {
      blob_types   = ["blockBlob"]
      prefix_match = ["camera-images/camera/"]
    }
    actions {
      base_blob {
        delete_after_days_since_creation_greater_than = 30
      }
    }
  }
}
