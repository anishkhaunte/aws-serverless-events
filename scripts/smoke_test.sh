#!/usr/bin/env bash
# Sends one event to the deployed API, waits for the queue consumer, then reads it back.
# Usage: ./scripts/smoke_test.sh [tenant-id]
set -euo pipefail

cd "$(dirname "$0")/.."
API_URL="$(terraform -chdir=infra output -raw api_url)"
TENANT="${1:-acme}"

echo "POST $API_URL/tenants/$TENANT/events"
curl -sS -X POST "$API_URL/tenants/$TENANT/events" \
  -H 'content-type: application/json' \
  -d '{"type": "order.created", "payload": {"orderId": "A-1001", "amount": 499}}'
echo

echo "Waiting 5 seconds for the queue consumer..."
sleep 5

echo "GET $API_URL/tenants/$TENANT/events?limit=5"
curl -sS "$API_URL/tenants/$TENANT/events?limit=5" | python3 -m json.tool
