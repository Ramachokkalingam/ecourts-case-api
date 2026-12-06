import json

import pytest

from ecourts_api.adapter import CaseQuery, ECourtsDistrictAdapter
from ecourts_api.captcha import FixedSolver
from ecourts_api.client import EcourtsClient
from ecourts_api.errors import CaptchaError, PendingCaptureError, PortalError, ValidationError
from ecourts_api.sandbox import FixtureSession

QUERY = CaseQuery.from_dict(
    {"state_code": "26", "dist_code": "1", "court_complex_code": "1", "case_type": "1",
     "case_no": "100", "year": "2024"}
)


def adapter_for(spec, session, mode="sandbox", source="sandbox:synthetic", attempts=3):
    client = EcourtsClient(spec, session, sleep=lambda _s: None)
    return ECourtsDistrictAdapter(
        spec, client, FixedSolver("abc123"), mode=mode, data_source=source,
        max_captcha_attempts=attempts,
    )


def test_sandbox_search_is_labelled_synthetic(spec, fixture_session):
    result, state = adapter_for(spec, fixture_session).search_case(QUERY)
    assert result["data_source"] == "sandbox:synthetic"
    assert result["warning"] == "Synthetic fixture data. Not a real case."
    assert result["fields_verified"] is False
    assert result["tables"] == [[["label_1", "value_1"], ["label_2", "value_2"]]]
    assert state["app_token"] == "SANDBOXTOKEN2"
    assert state["cookies"] == {"SANDBOX_SESSION": "sandbox-cookie"}


def test_form_mirrors_the_browser(spec, fixture_session):
    adapter_for(spec, fixture_session).search_case(QUERY)
    post = [c for c in fixture_session.calls if c["method"] == "POST"][0]
    sent = post["data"]
    assert sent[:4] == [("case_type", "1"), ("search_case_no", "100"), ("rgyear", "2024"),
                        ("case_captcha_code", "abc123")]
    assert ("case_no", "100") in sent
    assert sent.count(("rgyear", "2024")) == 2  # the portal's JS really sends it twice
    assert sent[-2:] == [("ajax_req", "true"), ("app_token", "SANDBOXTOKEN1")]


def test_live_mode_refuses_unverified_endpoints_before_any_request(spec, fixture_session):
    with pytest.raises(PendingCaptureError) as err:
        adapter_for(spec, fixture_session, mode="live", source="live").search_case(QUERY)
    assert set(err.value.endpoint_ids) == {"landing", "captcha_image", "submit_case_no"}
    assert fixture_session.calls == []


def test_live_mode_runs_once_verified(verified_spec, fixture_session):
    result, _ = adapter_for(verified_spec, fixture_session, mode="live",
                            source="live").search_case(QUERY)
    assert result["fields_verified"] is True
    assert "warning" not in result


def _session_with_submit_bodies(fixture_dir, tmp_path, bodies):
    import shutil

    for name in ("landing.html", "captcha.png"):
        shutil.copy(fixture_dir / name, tmp_path / name)
    files = []
    for i, body in enumerate(bodies):
        name = f"submit_{i}.json"
        (tmp_path / name).write_text(json.dumps(body))
        files.append(name)
    manifest = {
        "source": "synthetic",
        "responses": [
            {"method": "GET", "match": "p=casestatus/index", "files": ["landing.html"]},
            {"method": "GET", "match": "securimage_show.php", "content_type": "image/png",
             "files": ["captcha.png"]},
            {"method": "POST", "match": "p=casestatus/submitCaseNo",
             "content_type": "application/json", "files": files},
        ],
    }
    return FixtureSession(tmp_path, manifest)


def test_captcha_rejection_retries_with_a_new_image(spec, fixture_dir, tmp_path):
    session = _session_with_submit_bodies(
        fixture_dir, tmp_path,
        [{"status": 0, "app_token": "T2"}, {"status": 1, "app_token": "T3", "case_data": ""}],
    )
    result, _ = adapter_for(spec, session).search_case(QUERY)
    assert result["captcha_attempts"] == 2
    captcha_fetches = [c for c in session.calls if "securimage" in c["url"]]
    assert len(captcha_fetches) == 2


def test_gives_up_after_max_captcha_attempts(spec, fixture_dir, tmp_path):
    session = _session_with_submit_bodies(fixture_dir, tmp_path, [{"status": 0}])
    with pytest.raises(CaptchaError):
        adapter_for(spec, session, attempts=2).search_case(QUERY)


def test_unknown_status_is_not_guessed(spec, fixture_dir, tmp_path):
    session = _session_with_submit_bodies(fixture_dir, tmp_path, [{"status": 2}])
    with pytest.raises(PortalError, match="not a known value"):
        adapter_for(spec, session).search_case(QUERY)


def test_resumed_session_skips_landing(spec, fixture_session):
    state = {"app_token": "RESUMED1", "cookies": {"SANDBOX_SESSION": "old"}}
    adapter_for(spec, fixture_session).search_case(QUERY, session_state=state)
    assert not any("casestatus/index" in c["url"] for c in fixture_session.calls)
    post = [c for c in fixture_session.calls if c["method"] == "POST"][0]
    assert ("app_token", "RESUMED1") in post["data"]


@pytest.mark.parametrize(
    "body, message",
    [
        ({}, "missing fields"),
        ({"state_code": "a", "dist_code": "1", "court_complex_code": "1", "case_type": "1",
          "case_no": "1", "year": "2024"}, "must be digits: state_code"),
        ({"state_code": "1", "dist_code": "1", "court_complex_code": "1", "case_type": "1",
          "case_no": "1", "year": "1800"}, "year out of range"),
        ([], "JSON object"),
    ],
)
def test_query_validation(body, message):
    with pytest.raises(ValidationError, match=message):
        CaseQuery.from_dict(body)
