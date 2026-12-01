"""SQS consumer: stores each queued event in DynamoDB.

* Idempotent. SQS delivers a message at least once, so the same event can arrive
  twice. The write only succeeds if (tenantId, eventId) is not stored yet; a
  duplicate is logged and skipped instead of failing.
* Partial batch failures. Only the messages that failed go back to the queue;
  the rest of the batch is not reprocessed. After 3 failed attempts SQS moves a
  message to the dead-letter queue, where a CloudWatch alarm picks it up.
"""

import json
import os
import time
from datetime import datetime, timezone

from shared import aws_client, error_code, logger

SECONDS_PER_DAY = 24 * 60 * 60


def to_item(message, now):
    retention_days = int(os.environ.get("RETENTION_DAYS", "30"))
    return {
        "tenantId": {"S": message["tenantId"]},
        "eventId": {"S": message["eventId"]},
        "eventType": {"S": message["type"]},
        "payload": {"S": json.dumps(message.get("payload", {}))},
        "receivedAt": {"S": message["receivedAt"]},
        "storedAt": {"S": datetime.fromtimestamp(now, timezone.utc).isoformat()},
        # DynamoDB TTL deletes the item after the retention period, for free.
        "expiresAt": {"N": str(int(now) + retention_days * SECONDS_PER_DAY)},
    }


def store(message):
    item = to_item(message, time.time())
    log_fields = {"tenantId": message["tenantId"], "eventId": message["eventId"]}
    try:
        aws_client("dynamodb").put_item(
            TableName=os.environ["TABLE_NAME"],
            Item=item,
            ConditionExpression="attribute_not_exists(eventId)",
        )
    except Exception as exc:
        if error_code(exc) == "ConditionalCheckFailedException":
            logger.info("duplicate_skipped", extra=log_fields)
            return
        raise
    logger.info("event_stored", extra=log_fields)


def handler(event, context):
    failures = []
    for record in event.get("Records", []):
        try:
            store(json.loads(record["body"]))
        except Exception:
            logger.exception("event_failed", extra={"messageId": record.get("messageId")})
            failures.append({"itemIdentifier": record["messageId"]})
    return {"batchItemFailures": failures}
