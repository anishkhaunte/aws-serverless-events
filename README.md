# Multi-tenant event ingestion API on AWS

![CI](https://github.com/anishkhaunte/aws-serverless-events/actions/workflows/ci.yml/badge.svg)

A small serverless backend that accepts events for many tenants over HTTP, queues them, and stores each event only once even if the queue delivers it twice. It is built with AWS Lambda (Python), API Gateway, SQS, DynamoDB and CloudWatch, defined entirely in Terraform, and runs within the AWS Free Tier.

## Architecture

```mermaid
flowchart LR
    C[Client] -->|POST /tenants/id/events| API[API Gateway<br/>HTTP API]
    C -->|GET /tenants/id/events| API
    API --> I[Lambda: ingest]
    API --> Q[Lambda: query]
    I -->|SendMessage| SQS[(SQS queue)]
    SQS -->|batches of 10| P[Lambda: processor]
    P -->|conditional PutItem| DDB[(DynamoDB<br/>PK tenantId, SK eventId)]
    Q -->|Query one tenant| DDB
    SQS -.->|after 3 failed attempts| DLQ[(Dead-letter queue)]
    DLQ -.-> AL[CloudWatch alarm]
    AL -.-> SNS[SNS email]
```

1. **ingest** validates the request, puts the event on SQS and returns `202 Accepted` at once. A slow or unavailable database never slows down or fails an API call.
2. **processor** reads batches from SQS and writes each event to DynamoDB.
3. **query** returns a tenant's latest events, newest first.

## Design decisions

| Concern | What this project does |
|---|---|
| Decoupling | The API only enqueues; storage happens asynchronously behind SQS. |
| Idempotency | SQS delivers at least once, so the processor writes with `attribute_not_exists(eventId)`. A redelivered message is skipped, never stored twice. |
| Failure handling | The processor reports partial batch failures, so only failed messages are retried. After 3 attempts SQS moves a message to a dead-letter queue and a CloudWatch alarm emails the owner. |
| Tenant isolation | The DynamoDB partition key is the tenant ID and every read is a `Query` on one partition, so one tenant can never read another's events. |
| Least privilege | Each function has its own IAM role with one action on one resource (plus writing its own logs). For example, `ingest` can only `sqs:SendMessage` to one queue. |
| Infrastructure as code | Every resource is in Terraform; `terraform destroy` removes all of it. |
| Cost | Provisioned DynamoDB capacity inside the always-free tier, arm64 (Graviton) Lambdas, 7-day log retention, 30-day item TTL and API throttling. |
| Observability | Structured JSON logs, queryable in CloudWatch Logs Insights, and an alarm on the dead-letter queue. |
| Testing | 18 pytest tests run against in-memory fakes of SQS and DynamoDB, including an end-to-end POST, process, GET test. CI runs the tests plus `terraform fmt` and `terraform validate`. |

## API

**Send an event**

```bash
curl -X POST "$API_URL/tenants/acme/events" \
  -H 'content-type: application/json' \
  -d '{"type": "order.created", "payload": {"orderId": "A-1001", "amount": 499}}'
```

```json
{"eventId": "1796109600123-9f2c41ab", "status": "queued"}
```

**Read a tenant's latest events**

```bash
curl "$API_URL/tenants/acme/events?limit=5"
```

```json
{
  "tenantId": "acme",
  "count": 1,
  "events": [
    {
      "eventId": "1796109600123-9f2c41ab",
      "type": "order.created",
      "payload": {"orderId": "A-1001", "amount": 499},
      "receivedAt": "2026-12-01T07:20:00.123000+00:00",
      "storedAt": "2026-12-01T07:20:00.412000+00:00"
    }
  ]
}
```

Rules: tenant IDs are 3-40 lowercase letters, digits or hyphens; `type` is required; `payload` must be a JSON object; bodies are limited to 16 KB; `limit` is 1-50 (default 20).

## Run it yourself

You need an AWS account, [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) 2.32 or later, [Terraform](https://developer.hashicorp.com/terraform/install) 1.6 or later, and [uv](https://docs.astral.sh/uv/getting-started/installation/), which installs Python 3.13 for you.

```bash
aws login                                                  # short-lived credentials, no access keys
cp infra/terraform.tfvars.example infra/terraform.tfvars   # put your email in it
uv sync                                                    # creates .venv and uv.lock (commit uv.lock)

make test      # unit tests, no AWS needed
make deploy    # terraform init + apply (about 1 minute)
make smoke     # POST an event, then GET it back
make poison    # optional: watch a bad message reach the dead-letter queue and fire the alarm
make destroy   # remove everything
```

Confirm the SNS subscription email after deploying, or the alarm cannot email you.

## Cost

Everything stays inside the AWS always-free tier at demo traffic:

| Service | Used here | Always-free monthly limit |
|---|---|---|
| Lambda | 3 functions, 128 MB, arm64 | 1M requests, 400,000 GB-seconds |
| SQS | 1 queue + 1 dead-letter queue | 1M requests |
| DynamoDB | 1 table, 5 read / 5 write capacity units | 25 RCU, 25 WCU, 25 GB |
| CloudWatch | 1 alarm, logs kept 7 days | 10 alarms, 5 GB of logs |
| SNS | Alert emails | 1,000 emails |
| API Gateway (HTTP API) | A few hundred demo calls | Not always free for new accounts; about $1 per million calls, paid from Free Tier credits |

Note: Lambda long-polls the queue even when it is idle, which uses roughly 650,000 of the 1M free SQS requests a month. Deploy one copy at a time, and run `make destroy` when you no longer need it.

## Project layout

```
src/            Lambda code: ingest.py, processor.py, query.py, shared.py
pyproject.toml  uv project: Python version, dev dependencies, pytest settings
tests/          pytest suite with in-memory SQS and DynamoDB fakes
infra/          Terraform: main.tf (API, Lambda, SQS, DynamoDB, IAM), monitoring.tf, variables, outputs
scripts/        smoke test and dead-letter queue demo
.github/        CI workflow
```

## Screenshots

**API call** (`make smoke`: POST an event, then GET it back)

![API call](docs/screenshots/api-call.png)

**DynamoDB items**: events stored per tenant

![DynamoDB items](docs/screenshots/dynamodb-items.png)

**CloudWatch Logs Insights**: structured logs across all three Lambdas

![CloudWatch Logs Insights](docs/screenshots/logs-insights.png)

**Dead-letter queue alarm**: fires after `make poison`

![Dead-letter queue alarm](docs/screenshots/dlq-alarm.png)

## What I would add next

- JWT authorizer (Amazon Cognito) so each caller can only use its own tenant ID
- Remote Terraform state in S3 and a GitHub Actions deploy job using OIDC (no stored AWS keys)
- Pagination for `GET` with DynamoDB's `LastEvaluatedKey`
