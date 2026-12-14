resource "random_password" "pg" {
  length           = 24
  special          = true
  override_special = "-_.~"
}

resource "azurerm_postgresql_flexible_server" "main" {
  name                          = "${local.name}-pg-${local.suffix}"
  resource_group_name           = azurerm_resource_group.main.name
  location                      = azurerm_resource_group.main.location
  version                       = "16"
  public_network_access_enabled = true

  administrator_login    = "lab3admin"
  administrator_password = random_password.pg.result
  sku_name               = "B_Standard_B1ms"
  storage_mb             = 32768
  backup_retention_days  = 7

  tags = local.tags

  lifecycle {
    ignore_changes = [zone]
  }
}

resource "azurerm_postgresql_flexible_server_database" "telemetry" {
  name      = "telemetry"
  server_id = azurerm_postgresql_flexible_server.main.id
  charset   = "UTF8"
  collation = "en_US.utf8"
}

resource "azurerm_postgresql_flexible_server_firewall_rule" "azure_services" {
  name             = "allow-azure-services"
  server_id        = azurerm_postgresql_flexible_server.main.id
  start_ip_address = "0.0.0.0"
  end_ip_address   = "0.0.0.0"
}

resource "azurerm_postgresql_flexible_server_firewall_rule" "admin" {
  count            = var.admin_ip == "" ? 0 : 1
  name             = "admin"
  server_id        = azurerm_postgresql_flexible_server.main.id
  start_ip_address = var.admin_ip
  end_ip_address   = var.admin_ip
}

locals {
  pg_dsn = join(" ", [
    "host=${azurerm_postgresql_flexible_server.main.fqdn}",
    "port=5432",
    "dbname=${azurerm_postgresql_flexible_server_database.telemetry.name}",
    "user=${azurerm_postgresql_flexible_server.main.administrator_login}",
    "password=${random_password.pg.result}",
    "sslmode=require",
  ])
}
