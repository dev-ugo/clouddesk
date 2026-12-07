locals {
  location = "francecentral"

  common_tags = {
    environment = "dev"
    owner       = "dev-ugo"
    project     = "clouddesk"
    managed_by  = "terraform"
  }
}
