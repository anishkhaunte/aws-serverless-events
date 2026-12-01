#!/usr/bin/env bash
# Puts a malformed message straight onto the queue (skipping the API's validation)
# to show the failure path: 3 failed attempts -> dead-letter queue -> alarm -> email.
set -euo pipefail

cd "$(dirname "$0")/.."
REGION="$(terraform -chdir=infra output -raw region)"
QUEUE_URL="$(terraform -chdir=infra output -raw queue_url)"
DLQ_URL="$(terraform -chdir=infra output -raw dlq_url)"

aws sqs send-message --region "$REGION" --queue-url "$QUEUE_URL" --message-body 'this is not JSON' > /dev/null

echo "Sent a malformed message."
echo "The processor will fail it 3 times, about a minute apart, then SQS moves it to the"
echo "dead-letter queue. The CloudWatch alarm emails you within about 10 minutes."
echo
echo "Check the dead-letter queue in ~4 minutes with:"
echo "  aws sqs get-queue-attributes --region $REGION --queue-url $DLQ_URL --attribute-names ApproximateNumberOfMessages"
