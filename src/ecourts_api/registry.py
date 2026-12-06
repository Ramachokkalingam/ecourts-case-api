"""Endpoint registry: every portal call is listed, with an honest verification status."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from importlib import resources
from pathlib import Path

import yaml

from .errors import PendingCaptureError


class Status(StrEnum):
    VERIFIED = "verified"
    PENDING = "pending_capture"


@dataclass(frozen=True)
class Endpoint:
    id: str
    method: str
    route: str
    status: Status
    request_fields: tuple[str, ...] = ()
    evidence: tuple[str, ...] = ()
    notes: str = ""

    @property
    def verified(self) -> bool:
        return self.status is Status.VERIFIED


@dataclass(frozen=True)
class PortalSpec:
    name: str
    display_name: str
    base_url: str
    landing_route: str
    min_interval_s: float
    ajax_headers: dict[str, str]
    token_name: str
    token_error_separator: str
    captcha_image_path: str
    endpoints: dict[str, Endpoint] = field(default_factory=dict)

    def endpoint(self, endpoint_id: str) -> Endpoint:
        try:
            return self.endpoints[endpoint_id]
        except KeyError:
            raise KeyError(f"{self.name} has no endpoint {endpoint_id!r}") from None

    def require_verified(self, *endpoint_ids: str) -> None:
        pending = [e for e in endpoint_ids if not self.endpoint(e).verified]
        if pending:
            raise PendingCaptureError(pending)

    def status_report(self) -> list[dict]:
        return [
            {
                "id": ep.id,
                "method": ep.method,
                "route": ep.route,
                "status": ep.status.value,
                "evidence": list(ep.evidence),
            }
            for ep in self.endpoints.values()
        ]


def _parse_endpoint(endpoint_id: str, raw: dict) -> Endpoint:
    method = str(raw.get("method", "")).upper()
    if method not in {"GET", "POST"}:
        raise ValueError(f"endpoint {endpoint_id}: method must be GET or POST, got {method!r}")
    try:
        status = Status(raw.get("status"))
    except ValueError:
        allowed = ", ".join(s.value for s in Status)
        raise ValueError(
            f"endpoint {endpoint_id}: status must be one of {allowed}, got {raw.get('status')!r}"
        ) from None
    if not raw.get("route"):
        raise ValueError(f"endpoint {endpoint_id}: route is required")
    return Endpoint(
        id=endpoint_id,
        method=method,
        route=str(raw["route"]),
        status=status,
        request_fields=tuple(raw.get("request_fields") or ()),
        evidence=tuple(str(e) for e in raw.get("evidence") or ()),
        notes=str(raw.get("notes") or "").strip(),
    )


def load_portal(name: str = "ecourts_district", path: str | Path | None = None) -> PortalSpec:
    """Load a portal spec from the packaged YAML, or from ``path`` if given."""
    if path is not None:
        text = Path(path).read_text(encoding="utf-8")
    else:
        text = resources.files("ecourts_api").joinpath(f"portals/{name}.yaml").read_text(
            encoding="utf-8"
        )
    raw = yaml.safe_load(text)
    token = raw.get("token") or {}
    captcha = raw.get("captcha") or {}
    endpoints = {
        eid: _parse_endpoint(eid, spec) for eid, spec in (raw.get("endpoints") or {}).items()
    }
    return PortalSpec(
        name=raw["name"],
        display_name=raw.get("display_name", raw["name"]),
        base_url=raw["base_url"].rstrip("/"),
        landing_route=raw["landing_route"],
        min_interval_s=float(raw.get("min_interval_s", 2.0)),
        ajax_headers={str(k): str(v) for k, v in (raw.get("ajax_headers") or {}).items()},
        token_name=token.get("name", "app_token"),
        token_error_separator=token.get("error_separator", "#####"),
        captcha_image_path=captcha.get("image_path", ""),
        endpoints=endpoints,
    )
