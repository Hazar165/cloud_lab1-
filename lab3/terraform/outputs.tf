output "ingest_url" {
  description = "Публічна адреса приймача (EMULATOR_URL)."
  value       = "https://${azurerm_function_app_flex_consumption.main.default_hostname}"
}

output "api_key" {
  description = "Ключ для заголовка x-api-key (terraform output -raw api_key)."
  value       = random_password.api_key.result
  sensitive   = true
}

output "function_app_name" {
  value = azurerm_function_app_flex_consumption.main.name
}

output "resource_group" {
  value = azurerm_resource_group.main.name
}

output "servicebus_namespace" {
  value = azurerm_servicebus_namespace.main.name
}

output "postgres_fqdn" {
  value = azurerm_postgresql_flexible_server.main.fqdn
}

output "postgres_dsn" {
  description = "Для psql під час захисту (потрібен admin_ip)."
  value       = local.pg_dsn
  sensitive   = true
}

output "storage_account" {
  value = azurerm_storage_account.main.name
}

output "cosmos_account" {
  value = var.enable_cosmos ? azurerm_cosmosdb_account.main[0].name : null
}
