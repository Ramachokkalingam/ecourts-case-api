"""Read secrets from SSM Parameter Store, never from code or plain env vars.

Values are cached per container (one SSM call per cold start) and registered
with the log redactor, so they cannot leak into CloudWatch by accident.
"""

from __future__ import annotations

import os

from .logging_setup import register_secret

_cache: dict[str, str] = {}


def get_secret(name: str, client=None) -> str:
    """``name`` is relative to SECRETS_PREFIX, e.g. 'captcha_api_key'."""
    prefix = os.environ.get("SECRETS_PREFIX", "/ecourts-case-api/")
    full_name = f"{prefix}{name}"
    if full_name in _cache:
        return _cache[full_name]
    if client is None:
        import boto3

        client = boto3.client("ssm")
    value = client.get_parameter(Name=full_name, WithDecryption=True)["Parameter"]["Value"]
    register_secret(value)
    _cache[full_name] = value
    return value
