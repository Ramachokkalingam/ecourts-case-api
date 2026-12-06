"""ecourts-probe: replay the portal flow from your machine and save every raw response.

This is the capture tool. It ignores the verified/pending status on purpose,
because its job is to collect the evidence that lets you change that status.
It only reads public case status. It never logs in and never submits anything.

Examples
  ecourts-probe endpoints
  ecourts-probe call fill_district state_code=26
  ecourts-probe search --state 26 --dist 1 --complex 1 --case-type 1 --case-no 100 --year 2024
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

import requests

from .adapter import CaseQuery, ECourtsDistrictAdapter
from .captcha import build_solver
from .client import EcourtsClient
from .logging_setup import redact
from .registry import load_portal
from .sandbox import FixtureSession, packaged_fixture_dir

_EXT = {"application/json": "json", "text/html": "html", "image/png": "png", "image/jpeg": "jpg"}


class RecordingSession:
    """Wraps a requests-like session and writes each response to disk."""

    def __init__(self, inner, out_dir: Path):
        self.inner = inner
        self.out_dir = out_dir
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.count = 0

    @property
    def headers(self):
        return self.inner.headers

    @property
    def cookies(self):
        return self.inner.cookies

    def get(self, url, **kwargs):
        return self._record("GET", url, None, self.inner.get(url, **kwargs))

    def post(self, url, data=None, **kwargs):
        return self._record("POST", url, data, self.inner.post(url, data=data, **kwargs))

    def _record(self, method, url, data, resp):
        self.count += 1
        content_type = resp.headers.get("Content-Type", "").split(";")[0].strip()
        name = f"{self.count:02d}_{method.lower()}.{_EXT.get(content_type, 'bin')}"
        (self.out_dir / name).write_bytes(resp.content)
        fields = list(data.items()) if isinstance(data, dict) else list(data or [])
        entry = {
            "n": self.count,
            "method": method,
            "url": redact(url),
            "status": resp.status_code,
            "content_type": content_type,
            "file": name,
            "form": [[k, redact(f"{k}={v}").split("=", 1)[1]] for k, v in fields],
            "cookie_names": sorted(self.inner.cookies.keys()),
        }
        with (self.out_dir / "requests.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
        return resp


def _client(args, spec):
    if args.sandbox:
        inner = FixtureSession(packaged_fixture_dir(spec.name))
        sleep = lambda _s: None  # noqa: E731
    else:
        print("Live mode: requests go to the real portal, 2 seconds apart.", file=sys.stderr)
        inner = requests.Session()
        sleep = None
    out = Path(args.save_dir) / datetime.now().strftime("%Y%m%d-%H%M%S")
    session = RecordingSession(inner, out)
    client = EcourtsClient(spec, session, **({"sleep": sleep} if sleep else {}))
    return client, out


def cmd_endpoints(args) -> int:
    spec = load_portal(args.portal)
    for ep in spec.status_report():
        print(f"{ep['status']:<16} {ep['method']:<5} {ep['id']:<20} {ep['route']}")
    return 0


def cmd_call(args) -> int:
    spec = load_portal(args.portal)
    endpoint = spec.endpoint(args.endpoint)
    if endpoint.method != "POST":
        print(f"{endpoint.id} is a GET endpoint; use search or open the page", file=sys.stderr)
        return 2
    fields = dict(pair.split("=", 1) for pair in args.fields)
    client, out = _client(args, spec)
    client.open_session()
    payload = client.ajax(endpoint.route, fields)
    print(json.dumps(payload, indent=2, ensure_ascii=False)[:4000])
    print(f"\nRaw responses saved in {out}", file=sys.stderr)
    return 0


def cmd_search(args) -> int:
    spec = load_portal(args.portal)
    query = CaseQuery.from_dict(
        {
            "state_code": args.state,
            "dist_code": args.dist,
            "court_complex_code": args.complex,
            "est_code": args.est,
            "case_type": args.case_type,
            "case_no": args.case_no,
            "year": args.year,
        }
    )
    client, out = _client(args, spec)
    solver = build_solver("fixed" if args.sandbox else args.solver)
    # mode="sandbox" skips the registry check: this tool exists to produce the evidence.
    adapter = ECourtsDistrictAdapter(
        spec, client, solver, mode="sandbox", data_source="probe", max_captcha_attempts=3
    )
    result, _state = adapter.search_case(query)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    print(f"\nRaw responses saved in {out}. Review them before turning any into fixtures.",
          file=sys.stderr)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="ecourts-probe", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--portal", default="ecourts_district")
    parser.add_argument("--save-dir", default="captures")
    parser.add_argument("--sandbox", action="store_true", help="use packaged fixtures, no network")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("endpoints", help="list endpoints and their status").set_defaults(
        func=cmd_endpoints
    )

    call = sub.add_parser("call", help="POST one registered endpoint")
    call.add_argument("endpoint")
    call.add_argument("fields", nargs="*", metavar="key=value")
    call.set_defaults(func=cmd_call)

    search = sub.add_parser("search", help="run the case-number search")
    for flag in ("--state", "--dist", "--complex", "--case-type", "--case-no", "--year"):
        search.add_argument(flag, required=True)
    search.add_argument("--est", default="")
    search.add_argument("--solver", default="manual", choices=["manual", "ddddocr"])
    search.set_defaults(func=cmd_search)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
