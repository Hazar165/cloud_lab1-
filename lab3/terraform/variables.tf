variable "region" {
  type    = string
  default = "eu-north-1"
}

variable "alert_email" {
  description = "Пошта для сповіщень бюджету. Порожньо — бюджет не створюється."
  type        = string
  default     = ""
}

variable "budget_limit_usd" {
  type    = number
  default = 10
}

variable "admin_ip" {
  description = "Публічна IPv4 для psql під час захисту. Порожньо — база недоступна з інтернету."
  type        = string
  default     = ""

  validation {
    condition     = var.admin_ip == "" || can(cidrhost("${var.admin_ip}/32", 0))
    error_message = "admin_ip має бути IPv4 адресою або порожнім рядком."
  }
}

variable "max_delivery_count" {
  description = "Після скількох невдалих спроб повідомлення переходить у DLQ."
  type        = number
  default     = 3
}

variable "processor_max_concurrency" {
  description = "Максимум одночасних екземплярів обробника черги. Обмежує кількість з'єднань до PostgreSQL."
  type        = number
  default     = 3
}

variable "history_max_concurrency" {
  description = "Зарезервована конкурентність функції історії. 0 — без обмеження."
  type        = number
  default     = 0
}
