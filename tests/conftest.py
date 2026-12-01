"""Test setup: in-memory fakes for SQS and DynamoDB, so tests need no AWS account."""

import json
import os
import sys

sys.dont_write_bytecode = True  # keep src/ clean so the Lambda zip only holds source
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest  # noqa: E402

import shared  # noqa: E402


class FakeClientError(Exception):
    """Shaped like botocore's ClientError: the error code lives in .response."""

    def __init__(self, code):
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


class FakeSQS:
    def __init__(self):
        self.messages = []
        self.fail = False

    def send_message(self, QueueUrl, MessageBody):
        if self.fail:
            raise FakeClientError("ServiceUnavailable")
        self.messages.append(json.loads(MessageBody))
        return {"MessageId": f"msg-{len(self.messages)}"}


class FakeDynamoDB:
    def __init__(self):
        self.items = {}
        self.fail = False

    def put_item(self, TableName, Item, ConditionExpression=None):
        if self.fail:
            raise FakeClientError("ProvisionedThroughputExceededException")
        key = (Item["tenantId"]["S"], Item["eventId"]["S"])
        if ConditionExpression == "attribute_not_exists(eventId)" and key in self.items:
            raise FakeClientError("ConditionalCheckFailedException")
        self.items[key] = Item

    def query(self, TableName, KeyConditionExpression, ExpressionAttributeValues, ScanIndexForward, Limit):
        tenant = ExpressionAttributeValues[":tenant"]["S"]
        keys = sorted((k for k in self.items if k[0] == tenant), reverse=not ScanIndexForward)
        return {"Items": [self.items[k] for k in keys[:Limit]]}


@pytest.fixture
def sqs(monkeypatch):
    fake = FakeSQS()
    monkeypatch.setitem(shared._clients, "sqs", fake)
    monkeypatch.setenv("QUEUE_URL", "https://sqs.test/queue")
    return fake


@pytest.fixture
def dynamodb(monkeypatch):
    fake = FakeDynamoDB()
    monkeypatch.setitem(shared._clients, "dynamodb", fake)
    monkeypatch.setenv("TABLE_NAME", "events-test")
    return fake


def api_event(tenant_id, body=None, query=None):
    """A minimal API Gateway HTTP API (payload v2) event."""
    return {
        "pathParameters": {"tenantId": tenant_id},
        "queryStringParameters": query,
        "body": body,
        "isBase64Encoded": False,
    }


def sqs_event(*bodies):
    """A minimal SQS event as Lambda receives it."""
    return {"Records": [{"messageId": f"m{i}", "body": b} for i, b in enumerate(bodies)]}
