locals {
  name = var.project_name

  # One Lambda function per job. Each gets its own IAM role with only the
  # permissions listed here (plus writing to its own log group).
  functions = {
    ingest = {
      handler     = "ingest.handler"
      description = "POST /tenants/{tenantId}/events: validate and enqueue"
      environment = {
        QUEUE_URL = aws_sqs_queue.events.url
      }
      permissions = [
        { Effect = "Allow", Action = ["sqs:SendMessage"], Resource = aws_sqs_queue.events.arn },
      ]
    }
    processor = {
      handler     = "processor.handler"
      description = "SQS consumer: idempotent write to DynamoDB"
      environment = {
        TABLE_NAME     = aws_dynamodb_table.events.name
        RETENTION_DAYS = tostring(var.event_retention_days)
      }
      permissions = [
        { Effect = "Allow", Action = ["dynamodb:PutItem"], Resource = aws_dynamodb_table.events.arn },
        {
          Effect   = "Allow"
          Action   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
          Resource = aws_sqs_queue.events.arn
        },
      ]
    }
    query = {
      handler     = "query.handler"
      description = "GET /tenants/{tenantId}/events: newest events for one tenant"
      environment = {
        TABLE_NAME = aws_dynamodb_table.events.name
      }
      permissions = [
        { Effect = "Allow", Action = ["dynamodb:Query"], Resource = aws_dynamodb_table.events.arn },
      ]
    }
  }

  # HTTP route => Lambda function that handles it
  routes = {
    "POST /tenants/{tenantId}/events" = "ingest"
    "GET /tenants/{tenantId}/events"  = "query"
  }
}

# ---------------------------------------------------------------------------
# Storage: one DynamoDB table, partitioned by tenant
# ---------------------------------------------------------------------------

resource "aws_dynamodb_table" "events" {
  name = "${local.name}-events"

  # Provisioned, not on-demand: the always-free tier covers 25 RCU / 25 WCU of
  # provisioned capacity and nothing for on-demand requests.
  billing_mode   = "PROVISIONED"
  read_capacity  = 5
  write_capacity = 5

  hash_key  = "tenantId"
  range_key = "eventId"

  attribute {
    name = "tenantId"
    type = "S"
  }

  attribute {
    name = "eventId"
    type = "S"
  }

  ttl {
    attribute_name = "expiresAt"
    enabled        = true
  }
}

# ---------------------------------------------------------------------------
# Queue, with a dead-letter queue for events that fail 3 times
# ---------------------------------------------------------------------------

resource "aws_sqs_queue" "dlq" {
  name                      = "${local.name}-dlq"
  message_retention_seconds = 1209600 # 14 days, the maximum
  sqs_managed_sse_enabled   = true
}

resource "aws_sqs_queue" "events" {
  name                       = "${local.name}-queue"
  visibility_timeout_seconds = 60 # AWS recommends 6x the consumer's timeout (10 s)
  sqs_managed_sse_enabled    = true

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dlq.arn
    maxReceiveCount     = 3
  })
}

# ---------------------------------------------------------------------------
# Lambda functions (Python, arm64), each with a least-privilege IAM role
# ---------------------------------------------------------------------------

# All three functions share one zip of src/. boto3 is already in the Lambda
# runtime, so there are no dependencies to package.
data "archive_file" "src" {
  type        = "zip"
  source_dir  = "${path.module}/../src"
  output_path = "${path.module}/build/src.zip"
  excludes    = ["__pycache__"]
}

data "aws_iam_policy_document" "lambda_assume_role" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_cloudwatch_log_group" "fn" {
  for_each          = local.functions
  name              = "/aws/lambda/${local.name}-${each.key}"
  retention_in_days = var.log_retention_days
}

resource "aws_iam_role" "fn" {
  for_each           = local.functions
  name               = "${local.name}-${each.key}"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

resource "aws_iam_role_policy" "fn" {
  for_each = local.functions
  name     = "least-privilege"
  role     = aws_iam_role.fn[each.key].id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat(each.value.permissions, [
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.fn[each.key].arn}:*"
      },
    ])
  })
}

resource "aws_lambda_function" "fn" {
  for_each = local.functions

  function_name    = "${local.name}-${each.key}"
  description      = each.value.description
  role             = aws_iam_role.fn[each.key].arn
  runtime          = "python3.13"
  architectures    = ["arm64"] # Graviton: cheaper per GB-second than x86
  handler          = each.value.handler
  filename         = data.archive_file.src.output_path
  source_code_hash = data.archive_file.src.output_base64sha256
  memory_size      = 128
  timeout          = 10

  environment {
    variables = each.value.environment
  }

  logging_config {
    log_format = "JSON" # structured logs, queryable in CloudWatch Logs Insights
    log_group  = aws_cloudwatch_log_group.fn[each.key].name
  }

  depends_on = [aws_iam_role_policy.fn]
}

resource "aws_lambda_event_source_mapping" "queue_to_processor" {
  event_source_arn        = aws_sqs_queue.events.arn
  function_name           = aws_lambda_function.fn["processor"].arn
  batch_size              = 10
  function_response_types = ["ReportBatchItemFailures"] # retry only the failed messages
}

# ---------------------------------------------------------------------------
# HTTP API (API Gateway v2)
# ---------------------------------------------------------------------------

resource "aws_apigatewayv2_api" "http" {
  name          = "${local.name}-api"
  protocol_type = "HTTP"
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.http.id
  name        = "$default"
  auto_deploy = true

  # Throttling stops a public demo API from being abused or eating the free tier.
  default_route_settings {
    throttling_burst_limit = 20
    throttling_rate_limit  = 10
  }
}

resource "aws_apigatewayv2_integration" "fn" {
  for_each               = toset(values(local.routes))
  api_id                 = aws_apigatewayv2_api.http.id
  integration_type       = "AWS_PROXY"
  integration_method     = "POST" # API Gateway always invokes Lambda with POST
  integration_uri        = aws_lambda_function.fn[each.key].invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "fn" {
  for_each  = local.routes
  api_id    = aws_apigatewayv2_api.http.id
  route_key = each.key
  target    = "integrations/${aws_apigatewayv2_integration.fn[each.value].id}"
}

resource "aws_lambda_permission" "api" {
  for_each      = toset(values(local.routes))
  statement_id  = "AllowApiGatewayInvoke"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.fn[each.key].function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.http.execution_arn}/*/*"
}
