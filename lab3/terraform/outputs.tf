output "ingest_url" {
  description = "Публічна адреса приймача (EMULATOR_URL)."
  value       = trimsuffix(aws_apigatewayv2_stage.default.invoke_url, "/")
}

output "api_key" {
  value     = random_password.api_key.result
  sensitive = true
}

output "region" {
  value = var.region
}

output "queue_url" {
  value = aws_sqs_queue.measurements.url
}

output "dlq_url" {
  value = aws_sqs_queue.dlq.url
}

output "dlq_arn" {
  value = aws_sqs_queue.dlq.arn
}

output "raw_table" {
  value = aws_dynamodb_table.raw.name
}

output "images_bucket" {
  value = aws_s3_bucket.images.bucket
}

output "db_address" {
  value = aws_db_instance.main.address
}

output "postgres_dsn" {
  value     = local.pg_dsn
  sensitive = true
}

output "log_groups" {
  value = { for k, v in aws_cloudwatch_log_group.fn : k => v.name }
}
