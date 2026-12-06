"""HAR tooling, tested against a small hand-made HAR (not a real capture)."""

import json

import yaml

from ecourts_api.adapter import CaseQuery, ECourtsDistrictAdapter
from ecourts_api.captcha import FixedSolver
from ecourts_api.client import EcourtsClient
from ecourts_api.har import load_har, main, summarize, write_fixtures
from ecourts_api.sandbox import FixtureSession

BASE = "https://services.ecourts.gov.in/ecourtindia_v6"


def entry(method, url, status, mime, text, params=None, cookies=None, encoding=None):
    request = {"method": method, "url": url, "headers": []}
    if params is not None:
        request["postData"] = {
            "mimeType": "application/x-www-form-urlencoded",
            "params": [{"name": k, "value": v} for k, v in params],
        }
    content = {"mimeType": mime, "text": text}
    if encoding:
        content["encoding"] = encoding
    return {
        "startedDateTime": "2026-12-06T10:00:00Z",
        "request": request,
        "response": {"status": status, "content": content, "cookies": cookies or []},
    }


def make_har(tmp_path):
    import base64

    png = (tmp_path / "x.png")
    png.write_bytes(b"\x89PNG fake")
    entries = [
        entry("GET", f"{BASE}/?p=casestatus/index", 200, "text/html",
              '<a href="?p=home/index&app_token=REALTOKEN1">x</a>',
              cookies=[{"name": "SERVICES_SESSID", "value": "s3cr3t"}]),
        entry("GET", f"{BASE}/vendor/securimage/securimage_show.php?0.5", 200, "image/png",
              base64.b64encode(b"\x89PNG fake").decode(), encoding="base64"),
        entry("POST", f"{BASE}/?p=casestatus/submitCaseNo", 200, "application/json",
              json.dumps({"status": 1, "app_token": "REALTOKEN2", "case_data": "<table>"
                          "<tr><td>a</td><td>b</td></tr></table>"}),
              params=[("case_captcha_code", "XY12Z"), ("app_token", "REALTOKEN1")]),
        entry("GET", f"{BASE}/js/components.js", 200, "application/javascript", "//js"),
    ]
    path = tmp_path / "capture.har"
    path.write_text(json.dumps({"log": {"entries": entries}}))
    return path


def test_summarize_maps_requests_to_endpoints(spec, tmp_path):
    rows = summarize(load_har(make_har(tmp_path)), spec)
    assert [r["endpoint"] for r in rows] == ["landing", "captcha_image", "submit_case_no", None]
    assert rows[0]["cookies_set"] == ["SERVICES_SESSID"]
    assert ("case_captcha_code", "***") in rows[2]["form"]
    assert rows[2]["json_shape"] == {"status": "int", "app_token": "str", "case_data": "str"}


def test_fixtures_are_redacted_and_replayable(spec, tmp_path):
    out = tmp_path / "fixtures"
    manifest = write_fixtures(load_har(make_har(tmp_path)), spec, out, "capture.har")
    assert manifest["source"] == "har_capture"
    written = "".join(p.read_text(errors="ignore") for p in out.iterdir())
    assert "REALTOKEN1" not in written and "REALTOKEN2" not in written
    assert "s3cr3t" not in written

    # The redacted fixtures must still drive the adapter end to end.
    session = FixtureSession(out, yaml.safe_load((out / "manifest.yaml").read_text()))
    client = EcourtsClient(spec, session, sleep=lambda _s: None)
    adapter = ECourtsDistrictAdapter(spec, client, FixedSolver("x"), mode="sandbox",
                                     data_source="sandbox:har_capture")
    query = CaseQuery.from_dict({"state_code": "1", "dist_code": "1", "court_complex_code": "1",
                                 "case_type": "1", "case_no": "1", "year": "2024"})
    result, _ = adapter.search_case(query)
    assert result["tables"] == [[["a", "b"]]]
    assert "warning" not in result


def test_cli_summarize_runs(tmp_path, capsys):
    assert main(["summarize", str(make_har(tmp_path))]) == 0
    assert "submit_case_no" in capsys.readouterr().out
