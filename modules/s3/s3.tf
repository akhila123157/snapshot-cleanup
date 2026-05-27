resource "aws_s3_bucket" "snapshot_bucket" {
  bucket = var.bucket_name
}

variable "bucket_name" {}

output "bucket_name" {
  value = aws_s3_bucket.snapshot_bucket.bucket
}