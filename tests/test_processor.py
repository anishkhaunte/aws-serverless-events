import json
import time

import processor
from conftest import sqs_event


def message(event_id="1700000000000-aaaa", tenant="acme"):
    return json.dumps(
        {
            "tenantId": tenant,
            "eventId": event_id,
            "type": "order.created",
            "payload": {"orderId": "A-1"},
            "receivedAt": "2026-12-01T07:30:00+00:00",
        }
    )


def test_event_is_stored(dynamodb):
    result = processor.handler(sqs_event(message()), None)

    assert result == {"batchItemFailures": []}
    item = dynamodb.items[("acme", "1700000000000-aaaa")]
    assert item["eventType"] == {"S": "order.created"}
    assert json.loads(item["payload"]["S"]) == {"orderId": "A-1"}


def test_items_expire_after_retention_period(dynamodb, monkeypatch):
    monkeypatch.setenv("RETENTION_DAYS", "7")
    processor.handler(sqs_event(message()), None)

    expires_at = int(dynamodb.items[("acme", "1700000000000-aaaa")]["expiresAt"]["N"])
    assert abs(expires_at - (time.time() + 7 * 86400)) < 60


def test_duplicate_delivery_is_skipped_not_failed(dynamodb):
    processor.handler(sqs_event(message()), None)
    first_item = dynamodb.items[("acme", "1700000000000-aaaa")]

    result = processor.handler(sqs_event(message()), None)

    assert result == {"batchItemFailures": []}
    assert len(dynamodb.items) == 1
    assert dynamodb.items[("acme", "1700000000000-aaaa")] is first_item  # not overwritten


def test_only_bad_messages_are_reported_as_failures(dynamodb):
    result = processor.handler(
        sqs_event(message("1700000000000-aaaa"), "not json", '{"tenantId": "acme"}', message("1700000000001-bbbb")),
        None,
    )

    assert result == {"batchItemFailures": [{"itemIdentifier": "m1"}, {"itemIdentifier": "m2"}]}
    assert len(dynamodb.items) == 2


def test_database_errors_are_retried(dynamodb):
    dynamodb.fail = True
    result = processor.handler(sqs_event(message()), None)
    assert result == {"batchItemFailures": [{"itemIdentifier": "m0"}]}
