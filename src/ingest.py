"""POST /tenants/{tenantId}/events

Validates the event, puts it on the SQS queue and returns 202 Accepted straight
away. The processor function stores it in DynamoDB a moment later, so a slow or
unavailable database never slows down or fails the API call.
"""

import base64
import json
import os
import secrets
import time
from datetime import datetime, timezone

from shared import aws_client, is_valid_tenant_id, logger, response, tenant_id_from

MAX_BODY_BYTES = 16 * 1024
MAX_TYPE_LENGTH = 100


def new_event_id(now_ms):
    """Millisecond timestamp first, so event IDs sort by time inside a tenant."""
    return f"{now_ms:013d}-{secrets.token_hex(4)}"


def read_body(event):
    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    return raw


def validate(body):
    """Return (event_type, payload, error_message)."""
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return None, None, "body must be valid JSON"
    if not isinstance(data, dict):
        return None, None, "body must be a JSON object"

    event_type = data.get("type")
    if not isinstance(event_type, str) or not 0 < len(event_type) <= MAX_TYPE_LENGTH:
        return None, None, f"'type' must be a string of 1-{MAX_TYPE_LENGTH} characters"

    payload = data.get("payload", {})
    if not isinstance(payload, dict):
        return None, None, "'payload' must be a JSON object"

    return event_type, payload, None


def handler(event, context):
    tenant_id = tenant_id_from(event)
    if not is_valid_tenant_id(tenant_id):
        return response(400, {"error": "tenantId must be 3-40 lowercase letters, digits or hyphens"})

    body = read_body(event)
    if len(body.encode("utf-8")) > MAX_BODY_BYTES:
        return response(413, {"error": f"body must be at most {MAX_BODY_BYTES} bytes"})

    event_type, payload, error = validate(body)
    if error:
        return response(400, {"error": error})

    now_ms = int(time.time() * 1000)
    message = {
        "tenantId": tenant_id,
        "eventId": new_event_id(now_ms),
        "type": event_type,
        "payload": payload,
        "receivedAt": datetime.fromtimestamp(now_ms / 1000, timezone.utc).isoformat(),
    }

    try:
        aws_client("sqs").send_message(
            QueueUrl=os.environ["QUEUE_URL"],
            MessageBody=json.dumps(message),
        )
    except Exception:
        logger.exception("enqueue_failed", extra={"tenantId": tenant_id})
        return response(503, {"error": "could not accept the event right now, please retry"})

    logger.info("event_queued", extra={"tenantId": tenant_id, "eventId": message["eventId"], "type": event_type})
    return response(202, {"eventId": message["eventId"], "status": "queued"})
