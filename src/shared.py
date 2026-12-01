"""Helpers shared by the three Lambda functions."""

import json
import logging
import os
import re

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

# Lowercase letters, digits and hyphens, 3-40 chars, e.g. "acme" or "blue-bottle".
TENANT_ID_PATTERN = re.compile(r"[a-z0-9][a-z0-9-]{1,38}[a-z0-9]")

_clients = {}


def aws_client(service):
    """Create each boto3 client once per Lambda container and reuse it.

    boto3 ships with the Lambda Python runtime, so the deployment package has no
    dependencies. It is imported lazily so the unit tests run without boto3.
    """
    if service not in _clients:
        import boto3

        _clients[service] = boto3.client(service)
    return _clients[service]


def error_code(exc):
    """The AWS error code of a botocore ClientError, e.g. 'ConditionalCheckFailedException'."""
    return getattr(exc, "response", {}).get("Error", {}).get("Code")


def is_valid_tenant_id(value):
    return isinstance(value, str) and TENANT_ID_PATTERN.fullmatch(value) is not None


def tenant_id_from(event):
    return (event.get("pathParameters") or {}).get("tenantId")


def response(status_code, body):
    """An API Gateway HTTP API (payload v2) response with a JSON body."""
    return {
        "statusCode": status_code,
        "headers": {"content-type": "application/json"},
        "body": json.dumps(body),
    }
