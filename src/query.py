"""GET /tenants/{tenantId}/events?limit=20

Returns a tenant's most recent events, newest first. The DynamoDB partition key
is the tenant ID, so a query can only ever read that one tenant's events.
"""

import json
import os

from shared import aws_client, is_valid_tenant_id, response, tenant_id_from

DEFAULT_LIMIT = 20
MAX_LIMIT = 50


def parse_limit(event):
    raw = (event.get("queryStringParameters") or {}).get("limit")
    if raw is None:
        return DEFAULT_LIMIT
    if not raw.isdigit() or not 1 <= int(raw) <= MAX_LIMIT:
        return None
    return int(raw)


def from_item(item):
    return {
        "eventId": item["eventId"]["S"],
        "type": item["eventType"]["S"],
        "payload": json.loads(item["payload"]["S"]),
        "receivedAt": item["receivedAt"]["S"],
        "storedAt": item["storedAt"]["S"],
    }


def handler(event, context):
    tenant_id = tenant_id_from(event)
    if not is_valid_tenant_id(tenant_id):
        return response(400, {"error": "tenantId must be 3-40 lowercase letters, digits or hyphens"})

    limit = parse_limit(event)
    if limit is None:
        return response(400, {"error": f"limit must be a whole number from 1 to {MAX_LIMIT}"})

    result = aws_client("dynamodb").query(
        TableName=os.environ["TABLE_NAME"],
        KeyConditionExpression="tenantId = :tenant",
        ExpressionAttributeValues={":tenant": {"S": tenant_id}},
        ScanIndexForward=False,  # newest first, because event IDs start with a timestamp
        Limit=limit,
    )
    events = [from_item(item) for item in result.get("Items", [])]
    return response(200, {"tenantId": tenant_id, "count": len(events), "events": events})
