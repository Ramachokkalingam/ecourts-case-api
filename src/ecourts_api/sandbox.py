"""Offline mode: a stand-in for requests.Session that serves fixture files.

Each fixture set has a manifest that says where the files came from:

- ``synthetic``: hand-written to exercise the code paths. Not real responses.
- ``har_capture``: extracted from a real HAR by ``ecourts-har fixtures`` and redacted.

The source is passed through to API output, so sandbox data can never be
mistaken for live data.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

import requests
import yaml


@dataclass
class FakeResponse:
    status_code: int
    content: bytes
    headers: dict
    url: str

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    def json(self):
        return json.loads(self.text)


def packaged_fixture_dir(portal: str) -> Path:
    return Path(str(resources.files("ecourts_api").joinpath(f"fixtures/{portal}")))


class FixtureSession:
    def __init__(self, fixture_dir: str | Path, manifest: dict | None = None):
        self.dir = Path(fixture_dir)
        if manifest is None:
            manifest = yaml.safe_load((self.dir / "manifest.yaml").read_text(encoding="utf-8"))
        self.manifest = manifest
        self.source = manifest.get("source", "synthetic")
        self.headers: dict[str, str] = {}
        self.cookies = requests.cookies.RequestsCookieJar()
        self.calls: list[dict] = []
        self._served: dict[int, int] = {}

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def post(self, url, data=None, **kwargs):
        return self.request("POST", url, data=data, **kwargs)

    def request(self, method, url, data=None, headers=None, **_ignored):
        body = list(data.items()) if isinstance(data, dict) else (list(data) if data else None)
        self.calls.append({"method": method, "url": url, "data": body, "headers": headers or {}})

        for index, entry in enumerate(self.manifest.get("responses", [])):
            if entry["method"].upper() != method or entry["match"] not in url:
                continue
            files = entry["files"]
            served = self._served.get(index, 0)
            self._served[index] = served + 1
            name = files[min(served, len(files) - 1)]  # the last file repeats
            for cookie_name, value in (entry.get("set_cookies") or {}).items():
                self.cookies.set(cookie_name, value)
            return FakeResponse(
                status_code=int(entry.get("status", 200)),
                content=(self.dir / name).read_bytes(),
                headers={"Content-Type": entry.get("content_type", "text/html")},
                url=url,
            )
        raise LookupError(f"no fixture for {method} {url}")
