output "resource_group_name" {
  description = "Name of the CloudDesk Azure resource group."
  value       = azurerm_resource_group.clouddesk.name
}

output "storage_account_name" {
  description = "Name of the CloudDesk application storage account."
  value       = azurerm_storage_account.clouddesk.name
}

output "storage_blob_endpoint" {
  description = "Primary Blob service endpoint URL for the application storage account."
  value       = azurerm_storage_account.clouddesk.primary_blob_endpoint
}

output "documents_container_name" {
  description = "Name of the private Blob container storing uploaded documents."
  value       = azurerm_storage_container.documents.name
}

output "requests_container_name" {
  description = "Name of the private Blob container storing IT request JSON blobs."
  value       = azurerm_storage_container.requests.name
}
