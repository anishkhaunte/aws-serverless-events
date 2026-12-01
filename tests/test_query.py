import json

import ingest
import processor
import query
from conftest import api_event, sqs_event


def store(dynamodb, tenant, event_id, event_type="ping"):
    processor.store(
        {
            "tenantId": tenant,
            "eventId": event_id,
            "type": event_type,
            "payload": {},
            "receivedAt": "2026-12-01T07:30:00+00:00",
        }
    )


def get(tenant, limit=None):
    res = query.handler(api_event(tenant, query={"limit": limit} if limit else None), None)
    return res["statusCode"], json.loads(res["body"])


def test_returns_newest_first(dynamodb):
    for event_id in ["1700000000001-a", "1700000000003-c", "1700000000002-b"]:
        store(dynamodb, "acme", event_id)

    status, body = get("acme")

    assert status == 200
    assert [e["eventId"] for e in body["events"]] == ["1700000000003-c", "1700000000002-b", "1700000000001-a"]


def test_tenants_only_see_their_own_events(dynamodb):
    store(dynamodb, "acme", "1700000000001-a")
    store(dynamodb, "globex", "1700000000002-b")

    _, body = get("globex")

    assert body["tenantId"] == "globex"
    assert [e["eventId"] for e in body["events"]] == ["1700000000002-b"]


def test_limit(dynamodb):
    for i in range(5):
        store(dynamodb, "acme", f"170000000000{i}-x")

    assert get("acme", "2")[1]["count"] == 2
    for bad in ["0", "51", "abc", "-1", "2.5"]:
        assert get("acme", bad)[0] == 400, bad


def test_invalid_tenant_id_is_rejected(dynamodb):
    assert get("NOT_VALID")[0] == 400


def test_end_to_end_post_then_get(sqs, dynamodb):
    """POST an event, run the queued message through the processor, then GET it back."""
    ingest.handler(api_event("acme", json.dumps({"type": "order.created", "payload": {"amount": 499}})), None)
    processor.handler(sqs_event(*[json.dumps(m) for m in sqs.messages]), None)

    _, body = get("acme")

    [event] = body["events"]
    assert event["type"] == "order.created"
    assert event["payload"] == {"amount": 499}
