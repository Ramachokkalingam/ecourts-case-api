"""ecourts-har: read a browser HAR capture and turn it into evidence.

  ecourts-har summarize capture.har
      Prints the request sequence: method, route, status, form fields (secrets
      masked), cookies set, and the JSON keys each response returned. Use it to
      check the registry against what the browser really did.

  ecourts-har fixtures capture.har --out src/ecourts_api/fixtures/ecourts_district
      Writes the responses of registered endpoints as redacted fixture files and a
      manifest marked source: har_capture. It does not mark anything verified.
      You do that in the portal YAML after reviewing the files and adding a test.

Never commit a HAR. It holds your cookies. Check fixtures for personal data
(party names, addresses) before committing them.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import yaml

from .registry import PortalSpec, load_portal

SENSITIVE_FIELD = re.compile(r"(?i)(app_token|captcha|password|otp|sessid)")
_EXT = {"application/json": "json", "text/html": "html", "image/png": "png", "image/jpeg": "jpg"}


def load_har(path: str | Path) -> list[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data["log"]["entries"]


def route_of(url: str) -> str:
    parts = urlsplit(url)
    query = dict(parse_qsl(parts.query))
    return query.get("p") or parts.path


def match_endpoint(spec: PortalSpec, method: str, url: str) -> str | None:
    route = route_of(url)
    for ep in spec.endpoints.values():
        if ep.method != method:
            continue
        if route == ep.route or route.endswith("/" + ep.route):
            return ep.id
    return None


def form_fields(request: dict) -> list[tuple[str, str]]:
    post = request.get("postData") or {}
    if post.get("params"):
        return [(p["name"], p.get("value", "")) for p in post["params"]]
    text = post.get("text") or ""
    if "application/x-www-form-urlencoded" in post.get("mimeType", ""):
        return parse_qsl(text, keep_blank_values=True)
    return []


def response_body(response: dict) -> bytes:
    content = response.get("content") or {}
    text = content.get("text") or ""
    if content.get("encoding") == "base64":
        return base64.b64decode(text)
    return text.encode("utf-8")


def shape(value, depth: int = 0):
    """Describe JSON structure without its values."""
    if isinstance(value, dict) and depth < 3:
        return {k: shape(v, depth + 1) for k, v in value.items()}
    if isinstance(value, list):
        return [shape(value[0], depth + 1)] if value else []
    return type(value).__name__


def summarize(entries: list[dict], spec: PortalSpec) -> list[dict]:
    rows = []
    for i, entry in enumerate(entries, start=1):
        req, resp = entry["request"], entry["response"]
        mime = ((resp.get("content") or {}).get("mimeType") or "").split(";")[0]
        row = {
            "n": i,
            "method": req["method"],
            "route": route_of(req["url"]),
            "status": resp.get("status"),
            "mime": mime,
            "endpoint": match_endpoint(spec, req["method"], req["url"]),
            "form": [
                (k, "***" if SENSITIVE_FIELD.search(k) else v) for k, v in form_fields(req)
            ],
            "cookies_set": sorted(c["name"] for c in resp.get("cookies") or []),
        }
        if mime == "application/json":
            try:
                row["json_shape"] = shape(json.loads(response_body(resp)))
            except ValueError:
                row["json_shape"] = "unparseable"
        rows.append(row)
    return rows


def _token_values(entries: list[dict], token_name: str) -> list[str]:
    seen: list[str] = []
    for entry in entries:
        for k, v in form_fields(entry["request"]):
            if k == token_name and v and v not in seen:
                seen.append(v)
        try:
            body = json.loads(response_body(entry["response"]))
        except ValueError:
            continue
        if isinstance(body, dict) and body.get(token_name) and body[token_name] not in seen:
            seen.append(str(body[token_name]))
    return seen


def write_fixtures(entries: list[dict], spec: PortalSpec, out_dir: Path, har_name: str) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    tokens = _token_values(entries, spec.token_name)
    replacements = {t: f"REDACTEDTOKEN{i}" for i, t in enumerate(tokens, start=1)}
    by_endpoint: dict[str, dict] = {}
    for entry in entries:
        req, resp = entry["request"], entry["response"]
        endpoint_id = match_endpoint(spec, req["method"], req["url"])
        if not endpoint_id:
            continue
        mime = ((resp.get("content") or {}).get("mimeType") or "").split(";")[0]
        body = response_body(resp)
        if not mime.startswith("image/"):
            text = body.decode("utf-8", errors="replace")
            for real, placeholder in replacements.items():
                text = text.replace(real, placeholder)
            # Placeholders stay alphanumeric so the token-extraction code still works on them.
            body = text.encode("utf-8")
        slot = by_endpoint.setdefault(
            endpoint_id,
            {
                "endpoint": endpoint_id,
                "method": req["method"],
                "match": spec.endpoint(endpoint_id).route,
                "content_type": mime or "application/octet-stream",
                "files": [],
            },
        )
        name = f"{endpoint_id}_{len(slot['files']) + 1}.{_EXT.get(mime, 'bin')}"
        (out_dir / name).write_bytes(body)
        slot["files"].append(name)

    manifest = {
        "portal": spec.name,
        "source": "har_capture",
        "captured_from": har_name,
        "captured_at": entries[0].get("startedDateTime") if entries else None,
        "note": "Redacted responses from a real browser capture. Review for personal data.",
        "responses": list(by_endpoint.values()),
    }
    (out_dir / "manifest.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False))
    return manifest


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="ecourts-har", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--portal", default="ecourts_district")
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("summarize")
    s.add_argument("har")
    f = sub.add_parser("fixtures")
    f.add_argument("har")
    f.add_argument("--out", required=True)
    args = parser.parse_args(argv)

    spec = load_portal(args.portal)
    entries = load_har(args.har)
    if args.command == "summarize":
        for row in summarize(entries, spec):
            tag = row["endpoint"] or "-"
            print(f"{row['n']:>3} {row['method']:<5} {row['status']} {tag:<16} {row['route']}")
            if row["form"]:
                print("      form:", ", ".join(f"{k}={v}" for k, v in row["form"]))
            if row["cookies_set"]:
                print("      cookies set:", ", ".join(row["cookies_set"]))
            if "json_shape" in row:
                print("      json:", json.dumps(row["json_shape"]))
        return 0

    manifest = write_fixtures(entries, spec, Path(args.out), Path(args.har).name)
    written = sum(len(r["files"]) for r in manifest["responses"])
    print(f"Wrote {written} fixture files to {args.out}.", file=sys.stderr)
    print("Next: review them for personal data, add a parser test, then set the endpoint's",
          "status to verified in the portal YAML.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
