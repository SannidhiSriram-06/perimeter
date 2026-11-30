variable "region" {
  description = "AWS region."
  type        = string
  default     = "ap-south-1"
}

variable "name" {
  description = "Prefix for resource names."
  type        = string
  default     = "perimeter"
}

variable "admin_cidrs" {
  description = "Public addresses allowed to reach the Kubernetes API, for example [\"203.0.113.7/32\"]."
  type        = list(string)

  validation {
    condition     = length(var.admin_cidrs) > 0 && !contains(var.admin_cidrs, "0.0.0.0/0")
    error_message = "Give at least one address range, and not 0.0.0.0/0."
  }
}

variable "kubernetes_version" {
  description = "EKS version. null takes the current EKS default."
  type        = string
  default     = null
}

variable "node_instance_type" {
  description = "Worker node size. Smaller types run out of pod slots once monitoring, ArgoCD and Vault are installed."
  type        = string
  default     = "t3.large"
}

variable "node_count" {
  description = "Number of worker nodes."
  type        = number
  default     = 2
}

variable "db_instance_class" {
  description = "RDS instance size."
  type        = string
  default     = "db.t4g.micro"
}

variable "dynamo_table" {
  description = "Event store table. Must match PERIMETER_DYNAMO_TABLE."
  type        = string
  default     = "perimeter-events"
}

variable "github_repository" {
  description = "owner/name of the repository allowed to push images."
  type        = string
  default     = "SannidhiSriram-06/perimeter"
}

variable "create_github_oidc_provider" {
  description = "Set to false if the account already has the token.actions.githubusercontent.com provider."
  type        = bool
  default     = true
}

variable "budget_alert_email" {
  description = "Where to send the monthly budget alert. null creates no budget."
  type        = string
  default     = null
}

variable "monthly_budget_usd" {
  description = "Monthly cost budget in USD."
  type        = number
  default     = 30
}
