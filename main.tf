terraform {
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}
provider "aws" {
  region = var.region
}

module "iam" {
  source = "./modules/iam"
}

module "sns" {
  source    = "./modules/sns"
  sns_email = var.sns_email
}

# ADD THIS (missing usually)
module "s3" {
  source      = "./modules/s3"
  bucket_name = var.bucket_name
}

module "lambda" {
  source              = "./modules/lambda"
  role_arn            = module.iam.lambda_role_arn
  function_name       = var.lambda_function_name
  sns_topic_arn       = module.sns.sns_topic_arn
  bucket_name         = module.s3.bucket_name   # now works
}

module "eventbridge" {
  source        = "./modules/eventbridge"
  lambda_arn    = module.lambda.lambda_arn
  function_name = var.lambda_function_name
}

resource "aws_ssm_parameter" "snapshot_batch" {
  name  = "/snapshot-cleanup/batch-${formatdate("YYYY-MM-DD", timestamp())}"
  type  = "String"
  value = "pending"
}
