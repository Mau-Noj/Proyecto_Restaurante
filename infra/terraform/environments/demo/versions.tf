terraform {
  required_version = ">= 1.5"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }

  # Estado local a proposito: esto es una demo de un solo EC2, no la
  # arquitectura completa de environments/dev, asi que no vale la pena
  # el backend S3 + DynamoDB (ni los permisos IAM que eso pediria).
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = var.project_name
      Environment = "demo"
      ManagedBy   = "terraform"
    }
  }
}
