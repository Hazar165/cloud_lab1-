output "public_ip" {
  value = azurerm_public_ip.agw.ip_address
}

output "redis_fqdn" {
  value = azurerm_container_app.redis.ingress[0].fqdn
}

output "dashboard_id" {
  value = azurerm_portal_dashboard.main.id
}

output "azure_client_id" {
  value = azuread_application_registration.github.client_id
}

output "azure_tenant_id" {
  value = data.azurerm_client_config.current.tenant_id
}

output "azure_subscription_id" {
  value = data.azurerm_client_config.current.subscription_id
}
