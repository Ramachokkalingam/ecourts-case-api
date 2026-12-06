"""AWS Lambda entry point for API Gateway (REST proxy v1 and HTTP API v2 events).

Routes
  GET  /health         liveness and mode
  GET  /endpoints      every portal endpoint with its verification status
  POST /cases/search   case status by case number

Errors keep their meaning: 400 bad input, 501 pending capture, 502 portal or
captcha trouble, 503 blocked by the portal, 500 our own bug (no details leak).
"""

from __future__ import annotations

import base64
import json
import logging

from . import logging_setup
from .adapter import CaseQuery
from .config import Settings
from .errors import IntegrationError, ValidationError
from .service import CaseService

log = logging.getLogger(__name__)

# Built once per container and reused while the container stays warm.
# Nothing here holds request state: sessions live in DynamoDB.
_service: CaseService | None = None


def get_service() -> CaseService:
    global _service
    if _service is None:
        settings = Settings.from_env()
        logging_setup.configure(settings.log_level)
        _service = CaseService(settings)
    return _service


def reset_service(service: CaseService | None = None) -> None:
    """For tests: swap in a prepared service."""
    global _service
    _service = service


def _parse_event(event: dict) -> tuple[str, str, dict | None]:
    if "requestContext" in event and "http" in event.get("requestContext", {}):
        method = event["requestContext"]["http"]["method"]
        path = event.get("rawPath", "/")
        stage = event["requestContext"].get("stage")
        if stage and stage != "$default" and path.startswith(f"/{stage}/"):
            path = path[len(stage) + 1 :]
    else:
        method = event.get("httpMethod", "GET")
        path = event.get("resource") or event.get("path") or "/"
    raw_body = event.get("body")
    if raw_body and event.get("isBase64Encoded"):
        raw_body = base64.b64decode(raw_body).decode("utf-8")
    body = None
    if raw_body:
        try:
            body = json.loads(raw_body)
        except json.JSONDecodeError:
            raise ValidationError("body is not valid JSON") from None
    return method.upper(), path.rstrip("/") or "/", body


def _response(status: int, payload: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
        "body": json.dumps(payload),
    }


def lambda_handler(event, context):
    request_id = getattr(context, "aws_request_id", "local")
    try:
        method, path, body = _parse_event(event)
        service = get_service()
        if method == "GET" and path == "/health":
            return _response(200, {"ok": True, "mode": service.settings.mode})
        if method == "GET" and path == "/endpoints":
            return _response(200, service.endpoint_report())
        if method == "POST" and path == "/cases/search":
            query = CaseQuery.from_dict(body or {})
            return _response(200, service.search(query))
        return _response(404, {"error": "not_found", "path": path})
    except IntegrationError as exc:
        log.warning("request failed", extra={"error": exc.code, "request_id": request_id})
        return _response(
            exc.http_status,
            {"error": exc.code, "message": str(exc), "request_id": request_id, **exc.details()},
        )
    except Exception:
        log.exception("unhandled error", extra={"request_id": request_id})
        return _response(500, {"error": "internal_error", "request_id": request_id})
