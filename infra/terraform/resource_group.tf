# Resource group metadata stays in switzerlandnorth while hosted resources live in francecentral.
resource "azurerm_resource_group" "clouddesk" {
  name     = "rg-clouddesk-dev"
  location = "switzerlandnorth"
  tags = {
    environment = "dev"
    owner       = "dev-ugo"
    project     = "clouddesk"
  }
}
