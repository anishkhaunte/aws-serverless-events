variable "region" {
  description = "AWS region to deploy into."
  type        = string
  default     = "ap-south-1" # Mumbai
}

variable "project_name" {
  description = "Prefix for every resource name."
  type        = string
  default     = "tenant-events"
}

variable "alert_email" {
  description = "Email address alerted when events land in the dead-letter queue. Leave empty to skip."
  type        = string
  default     = ""
}

variable "event_retention_days" {
  description = "Days before DynamoDB TTL deletes a stored event."
  type        = number
  default     = 30
}

variable "log_retention_days" {
  description = "Days to keep Lambda logs in CloudWatch."
  type        = number
  default     = 7
}
