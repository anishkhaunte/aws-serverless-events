terraform {
  required_version = ">= 1.6"

  required_providers {
    aws = {
      # 6.23+ can use credentials from the `aws login` command (no access keys needed).
      source  = "hashicorp/aws"
      version = ">= 6.23, < 7.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.7"
    }
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Project   = var.project_name
      ManagedBy = "terraform"
    }
  }
}
