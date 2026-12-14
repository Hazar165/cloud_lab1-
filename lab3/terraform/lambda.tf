data "external" "lambda_package" {
  program = ["bash", "${path.module}/../scripts/build_lambda.sh"]
}

resource "random_password" "api_key" {
  length  = 40
  special = false
}

locals {
  package_path = data.external.lambda_package.result.path
  package_hash = data.external.lambda_package.result.hash

  functions = {
    ingest = {
      handler = "ingest.handler"
      timeout = 5
      memory  = 256
      in_vpc  = false
      env = {
        INGEST_API_KEY = random_password.api_key.result
        QUEUE_URL      = aws_sqs_queue.measurements.url
      }
    }
    process = {
      handler = "process.handler"
      timeout = 10
      memory  = 256
      in_vpc  = true
      env = {
        PG_DSN        = local.pg_dsn
        RAW_TABLE     = aws_dynamodb_table.raw.name
        IMAGES_BUCKET = aws_s3_bucket.images.bucket
      }
    }
    history = {
      handler = "history.handler"
      timeout = 10
      memory  = 256
      in_vpc  = true
      env = {
        INGEST_API_KEY      = random_password.api_key.result
        PG_DSN              = local.pg_dsn
        RAW_TABLE           = aws_dynamodb_table.raw.name
        IMAGES_BUCKET       = aws_s3_bucket.images.bucket
        PRESIGN_TTL_SECONDS = "600"
      }
    }
    uploads = {
      handler = "uploads.handler"
      timeout = 5
      memory  = 256
      in_vpc  = false
      env = {
        INGEST_API_KEY      = random_password.api_key.result
        IMAGES_BUCKET       = aws_s3_bucket.images.bucket
        PRESIGN_TTL_SECONDS = "600"
      }
    }
  }

  policies = {
    ingest = [
      {
        Effect   = "Allow"
        Action   = ["sqs:SendMessage"]
        Resource = aws_sqs_queue.measurements.arn
      },
    ]
    process = [
      {
        Effect   = "Allow"
        Action   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes", "sqs:ChangeMessageVisibility"]
        Resource = aws_sqs_queue.measurements.arn
      },
      {
        Effect   = "Allow"
        Action   = ["dynamodb:PutItem"]
        Resource = aws_dynamodb_table.raw.arn
      },
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = "${aws_s3_bucket.images.arn}/camera/*"
      },
      {
        Effect   = "Allow"
        Action   = ["s3:ListBucket"]
        Resource = aws_s3_bucket.images.arn
      },
    ]
    history = [
      {
        Effect   = "Allow"
        Action   = ["dynamodb:Query"]
        Resource = aws_dynamodb_table.raw.arn
      },
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = "${aws_s3_bucket.images.arn}/camera/*"
      },
    ]
    uploads = [
      {
        Effect   = "Allow"
        Action   = ["s3:PutObject"]
        Resource = "${aws_s3_bucket.images.arn}/camera/*"
      },
    ]
  }
}

data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "fn" {
  for_each           = local.functions
  name               = "${local.name}-${each.key}-${local.suffix}"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

resource "aws_iam_role_policy_attachment" "basic" {
  for_each   = { for k, v in local.functions : k => v if !v.in_vpc }
  role       = aws_iam_role.fn[each.key].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

resource "aws_iam_role_policy_attachment" "vpc" {
  for_each   = { for k, v in local.functions : k => v if v.in_vpc }
  role       = aws_iam_role.fn[each.key].name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaVPCAccessExecutionRole"
}

resource "aws_iam_role_policy" "fn" {
  for_each = local.policies
  name     = "${local.name}-${each.key}"
  role     = aws_iam_role.fn[each.key].id
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = each.value
  })
}

resource "aws_cloudwatch_log_group" "fn" {
  for_each          = local.functions
  name              = "/aws/lambda/${local.name}-${each.key}"
  retention_in_days = 7
}

resource "aws_lambda_function" "fn" {
  for_each         = local.functions
  function_name    = "${local.name}-${each.key}"
  role             = aws_iam_role.fn[each.key].arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = each.value.handler
  filename         = local.package_path
  source_code_hash = local.package_hash
  timeout          = each.value.timeout
  memory_size      = each.value.memory

  reserved_concurrent_executions = each.key == "history" && var.history_max_concurrency > 0 ? var.history_max_concurrency : -1

  environment {
    variables = each.value.env
  }

  dynamic "vpc_config" {
    for_each = each.value.in_vpc ? [1] : []
    content {
      subnet_ids         = aws_subnet.main[*].id
      security_group_ids = [aws_security_group.lambda.id]
    }
  }

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.fn[each.key].name
  }

  depends_on = [
    aws_iam_role_policy_attachment.basic,
    aws_iam_role_policy_attachment.vpc,
    aws_iam_role_policy.fn,
  ]
}

resource "aws_lambda_event_source_mapping" "process" {
  event_source_arn                   = aws_sqs_queue.measurements.arn
  function_name                      = aws_lambda_function.fn["process"].arn
  batch_size                         = 10
  maximum_batching_window_in_seconds = 1
  function_response_types            = ["ReportBatchItemFailures"]

  scaling_config {
    maximum_concurrency = var.processor_max_concurrency
  }
}
