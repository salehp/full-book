variable "region" {
  description = "AWS region to create everything in."
  type        = string
  default     = "us-east-1"
}

variable "name" {
  description = "Prefix for every resource name."
  type        = string
  default     = "fullbook"
}

variable "app_image_tag" {
  description = "Tag of the app image in the app repository, for example a git commit id."
  type        = string
}

variable "gateways_image_tag" {
  description = "Tag of the gateways image in the gateways repository, for example a git commit id."
  type        = string
}

variable "cpu_architecture" {
  description = "CPU architecture the images were built for. An image built on an Apple-silicon laptop is ARM64."
  type        = string
  default     = "ARM64"

  validation {
    condition     = contains(["ARM64", "X86_64"], var.cpu_architecture)
    error_message = "cpu_architecture must be ARM64 or X86_64."
  }
}

variable "allowed_cidr_blocks" {
  description = "Address ranges allowed to reach the app. There is no default on purpose: the app has no sign-on, so do not open it to the internet."
  type        = list(string)
}

variable "model_provider" {
  description = "Model provider for the app. Use scripted to run with no key."
  type        = string
  default     = "anthropic"
}

variable "model_name" {
  description = "Model name, used when the provider is not scripted."
  type        = string
  default     = "claude-sonnet-5-5"
}

variable "as_of_date" {
  description = "The fixed date the demo treats as today."
  type        = string
  default     = "2026-12-15"
}

variable "seed" {
  description = "Seed for the generated data."
  type        = number
  default     = 20261215
}

variable "db_instance_class" {
  description = "Instance class of the managed Postgres."
  type        = string
  default     = "db.t4g.micro"
}

variable "log_retention_days" {
  description = "How long container logs are kept."
  type        = number
  default     = 30
}

variable "environment" {
  description = "Passed to both images as ENVIRONMENT. Anything but dev makes them refuse the public default keys and passwords at start."
  type        = string
  default     = "staging"

  validation {
    condition     = contains(["test", "staging", "prod"], var.environment)
    error_message = "environment must be test, staging or prod. dev is for a laptop."
  }
}

variable "agent_tools_enabled" {
  description = "The kill switch (rule R11). Set to false and apply to refuse every tool call by an agent."
  type        = bool
  default     = true
}
