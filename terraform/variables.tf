variable "location" {
  type    = string
  default = "swedencentral"
}

variable "db_password" {
  type      = string
  sensitive = true

  validation {
    condition     = length(var.db_password) >= 8 && length(regexall("[/@\" ]", var.db_password)) == 0
    error_message = "db_password має містити щонайменше 8 символів і не може містити /, @, пробіл або лапки."
  }
}

variable "github_repo" {
  type = string

  validation {
    condition     = can(regex("^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", var.github_repo))
    error_message = "github_repo має бути у форматі owner/name."
  }
}

variable "alert_email" {
  type = string
}

variable "api_username" {
  type    = string
  default = "lab1"
}

variable "api_password" {
  type      = string
  sensitive = true

  validation {
    condition     = length(var.api_password) >= 8
    error_message = "api_password має містити щонайменше 8 символів."
  }
}

variable "cache_enabled" {
  type    = bool
  default = true
}

variable "cache_ttl_seconds" {
  type    = number
  default = 45

  validation {
    condition     = var.cache_ttl_seconds >= 30 && var.cache_ttl_seconds <= 60
    error_message = "cache_ttl_seconds має бути в межах 30–60 секунд."
  }
}

variable "jwt_secret" {
  type      = string
  sensitive = true

  validation {
    condition     = length(var.jwt_secret) >= 16
    error_message = "jwt_secret має містити щонайменше 16 символів."
  }
}
