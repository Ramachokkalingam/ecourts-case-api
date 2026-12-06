import base64
import json

import pytest

from ecourts_api import handler
from ecourts_api.captcha import FixedSolver
from ecourts_api.config import Settings
from ecourts_api.service import CaseService
from ecourts_api.storage import MemorySessionStore

SEARCH = {"state_code": "26", "dist_code": "1", "court_complex_code": "1", "case_type": "1",
          "case_no": "100", "year": "2024"}


class Ctx:
    aws_request_id = "req-123"


def rest_event(method, path, body=None):
    return {"httpMethod": method, "resource": path, "path": path,
            "body": json.dumps(body) if body is not None else None}


def http_v2_event(method, path, body=None, stage="v1"):
    return {
        "rawPath": f"/{stage}{path}",
        "requestContext": {"http": {"method": method}, "stage": stage},
        "body": base64.b64encode(json.dumps(body).encode()).decode() if body else None,
        "isBase64Encoded": bool(body),
    }


def call(event):
    resp = handler.lambda_handler(event, Ctx())
    return resp["statusCode"], json.loads(resp["body"])


@pytest.fixture
def use_service():
    def install(mode="sandbox", spec=None, **kwargs):
        service = CaseService(Settings(mode=mode), spec=spec,
                              session_store=MemorySessionStore(),
                              solver=FixedSolver("abc"), **kwargs)
        handler.reset_service(service)
        return service

    yield install
    handler.reset_service(None)


def test_health(use_service):
    use_service()
    assert call(rest_event("GET", "/health")) == (200, {"ok": True, "mode": "sandbox"})


def test_endpoint_report_shows_pending_status(use_service):
    use_service()
    status, body = call(rest_event("GET", "/endpoints"))
    assert status == 200
    assert {e["status"] for e in body["endpoints"]} == {"pending_capture"}


def test_sandbox_search_works_over_http_api_v2(use_service):
    use_service()
    status, body = call(http_v2_event("POST", "/cases/search", SEARCH))
    assert status == 200
    assert body["data_source"] == "sandbox:synthetic"


def test_live_search_returns_501_not_invented_data(use_service):
    use_service(mode="live")
    status, body = call(rest_event("POST", "/cases/search", SEARCH))
    assert status == 501
    assert body["error"] == "pending_capture"
    assert set(body["pending_endpoints"]) == {"landing", "captcha_image", "submit_case_no"}


def test_live_501_comes_before_loading_the_captcha_model():
    # Regression: the service used to build the ddddocr solver first, so a missing
    # model turned an honest 501 into a 500.
    service = CaseService(Settings(mode="live", captcha_solver="ddddocr"),
                          session_store=MemorySessionStore())
    handler.reset_service(service)
    try:
        status, body = call(rest_event("POST", "/cases/search", SEARCH))
    finally:
        handler.reset_service(None)
    assert status == 501
    assert service._solver is None


def test_live_search_keeps_session_between_invocations(use_service, verified_spec,
                                                       fixture_dir):
    from ecourts_api.sandbox import FixtureSession

    service = use_service(mode="live", spec=verified_spec,
                          http_session_factory=lambda: FixtureSession(fixture_dir))
    call(rest_event("POST", "/cases/search", SEARCH))
    stored = service.session_store.get(service.session_key)
    assert stored["app_token"] == "SANDBOXTOKEN2"


def test_bad_input_is_400(use_service):
    use_service()
    status, body = call(rest_event("POST", "/cases/search", {"case_no": "x"}))
    assert status == 400
    assert body["error"] == "bad_request"


def test_invalid_json_is_400(use_service):
    use_service()
    event = rest_event("POST", "/cases/search")
    event["body"] = "{not json"
    assert call(event)[0] == 400


def test_unknown_route_is_404(use_service):
    use_service()
    assert call(rest_event("GET", "/nope"))[0] == 404


def test_unexpected_errors_do_not_leak_details(use_service, monkeypatch):
    service = use_service()

    def boom(_query):
        raise RuntimeError("app_token=SECRET123 cookie leaked")

    monkeypatch.setattr(service, "search", boom)
    status, body = call(rest_event("POST", "/cases/search", SEARCH))
    assert status == 500
    assert body == {"error": "internal_error", "request_id": "req-123"}
