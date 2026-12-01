import base64
import json

import ingest
from conftest import api_event


def post(tenant_id, body):
    return ingest.handler(api_event(tenant_id, body), None)


def test_valid_event_is_queued_and_accepted(sqs):
    res = post("acme", json.dumps({"type": "order.created", "payload": {"orderId": "A-1"}}))

    assert res["statusCode"] == 202
    body = json.loads(res["body"])
    assert body["status"] == "queued"
    [message] = sqs.messages
    assert message["tenantId"] == "acme"
    assert message["eventId"] == body["eventId"]
    assert message["type"] == "order.created"
    assert message["payload"] == {"orderId": "A-1"}
    assert message["receivedAt"].endswith("+00:00")


def test_payload_is_optional(sqs):
    res = post("acme", json.dumps({"type": "ping"}))
    assert res["statusCode"] == 202
    assert sqs.messages[0]["payload"] == {}


def test_base64_body_is_decoded(sqs):
    event = api_event("acme", base64.b64encode(b'{"type": "ping"}').decode())
    event["isBase64Encoded"] = True
    assert ingest.handler(event, None)["statusCode"] == 202


def test_invalid_tenant_id_is_rejected(sqs):
    for tenant in ["", "AB", "Acme", "a", "acme_corp", "-acme", "x" * 41, None]:
        assert post(tenant, '{"type": "ping"}')["statusCode"] == 400, tenant
    assert sqs.messages == []


def test_invalid_bodies_are_rejected(sqs):
    bad_bodies = [
        None,
        "not json",
        "[1, 2]",
        "{}",
        '{"type": ""}',
        '{"type": 5}',
        json.dumps({"type": "x" * 101}),
        '{"type": "ping", "payload": [1]}',
    ]
    for body in bad_bodies:
        assert post("acme", body)["statusCode"] == 400, body
    assert sqs.messages == []


def test_oversized_body_is_rejected(sqs):
    body = json.dumps({"type": "big", "payload": {"data": "x" * 17_000}})
    assert post("acme", body)["statusCode"] == 413
    assert sqs.messages == []


def test_queue_failure_returns_503(sqs):
    sqs.fail = True
    assert post("acme", '{"type": "ping"}')["statusCode"] == 503


def test_event_ids_sort_by_time():
    earlier = ingest.new_event_id(1_700_000_000_000)
    later = ingest.new_event_id(1_700_000_000_001)
    assert earlier < later
    assert ingest.new_event_id(5) < ingest.new_event_id(1_700_000_000_000)  # fixed width
