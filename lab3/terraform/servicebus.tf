resource "azurerm_servicebus_namespace" "main" {
  name                = "${local.name}-sb-${local.suffix}"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  sku                 = "Basic"
  minimum_tls_version = "1.2"
  tags                = local.tags
}

resource "azurerm_servicebus_queue" "measurements" {
  name         = "measurements"
  namespace_id = azurerm_servicebus_namespace.main.id

  lock_duration = "PT1M"

  max_delivery_count = var.max_delivery_count

  default_message_ttl                  = "P1D"
  dead_lettering_on_message_expiration = true
}

resource "azurerm_servicebus_queue_authorization_rule" "functions" {
  name     = "functions"
  queue_id = azurerm_servicebus_queue.measurements.id
  listen   = true
  send     = true
  manage   = false
}
