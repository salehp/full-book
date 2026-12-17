# Full Book on AWS: the cloud path.
#
# This configuration is validated in CI and has never been applied.
# The product is the Docker Compose stack at the repository root.

terraform {
  # 1.11 or later, because the signing key is written with a write-only
  # argument and so never enters the state file.
  required_version = ">= 1.11"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.75"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.7"
    }
  }

  # No backend block. State is local until someone chooses where to keep it.
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project   = var.name
      ManagedBy = "terraform"
    }
  }
}
