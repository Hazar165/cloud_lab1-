variable "location" {
  type    = string
  default = "swedencentral"
}

variable "admin_ip" {
  description = "Публічна IPv4 адреса для psql під час захисту. Порожньо — доступу ззовні немає."
  type        = string
  default     = ""

  validation {
    condition     = var.admin_ip == "" || can(cidrhost("${var.admin_ip}/32", 0))
    error_message = "admin_ip має бути IPv4 адресою або порожнім рядком."
  }
}

variable "function_max_instances" {
  description = "Стеля масштабування функцій. Разом із PG_POOL_MAX обмежує кількість з'єднань до PostgreSQL."
  type        = number
  default     = 10
}

variable "pg_pool_max" {
  description = "Максимум з'єднань до PostgreSQL з одного екземпляра функцій."
  type        = number
  default     = 2
}

variable "max_delivery_count" {
  description = "Скільки разів Service Bus доставляє повідомлення, перш ніж перемістити його в DLQ."
  type        = number
  default     = 3
}

variable "enable_cosmos" {
  description = "Бонус 6: сирі дані в Cosmos DB."
  type        = bool
  default     = true
}
