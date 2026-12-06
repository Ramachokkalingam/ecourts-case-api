"""Portal adapters.

An adapter knows one portal's flow. The shared base enforces the rule that
matters most: in live mode, refuse to run any flow whose endpoints are not
verified. Adding a portal means a new YAML spec plus a small subclass that
says which endpoints the flow uses and how to build the search form.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass
from datetime import date

from .captcha import CaptchaSolver
from .client import EcourtsClient
from .errors import CaptchaError, PortalError, ValidationError
from .parsing import parse_tables
from .registry import PortalSpec

log = logging.getLogger(__name__)

SYNTHETIC_WARNING = "Synthetic fixture data. Not a real case."


@dataclass(frozen=True)
class CaseQuery:
    state_code: str
    dist_code: str
    court_complex_code: str
    case_type: str
    case_no: str
    year: str
    est_code: str = ""

    _NUMERIC = ("state_code", "dist_code", "court_complex_code", "case_type", "case_no", "year")

    @classmethod
    def from_dict(cls, data: dict) -> CaseQuery:
        if not isinstance(data, dict):
            raise ValidationError("body must be a JSON object")
        missing = [f for f in cls._NUMERIC if str(data.get(f, "")).strip() == ""]
        if missing:
            raise ValidationError("missing fields: " + ", ".join(missing))
        values = {f: str(data[f]).strip() for f in cls._NUMERIC}
        values["est_code"] = str(data.get("est_code", "")).strip()
        bad = [f for f in cls._NUMERIC if not values[f].isdigit()]
        if values["est_code"] and not values["est_code"].isdigit():
            bad.append("est_code")
        if bad:
            raise ValidationError("must be digits: " + ", ".join(bad))
        year = int(values["year"])
        if not 1950 <= year <= date.today().year + 1:
            raise ValidationError(f"year out of range: {year}")
        return cls(**values)


class PortalAdapter(ABC):
    name: str = ""
    case_search_endpoints: tuple[str, ...] = ()

    def __init__(
        self,
        spec: PortalSpec,
        client: EcourtsClient,
        solver: CaptchaSolver,
        *,
        mode: str,
        data_source: str,
        max_captcha_attempts: int = 3,
    ):
        if mode not in ("sandbox", "live"):
            raise ValueError(f"mode must be sandbox or live, got {mode!r}")
        self.spec = spec
        self.client = client
        self.solver = solver
        self.mode = mode
        self.data_source = data_source
        self.max_captcha_attempts = max_captcha_attempts

    def check_allowed(self) -> None:
        """Live mode never runs on unverified endpoints. Sandbox mode may, and says so."""
        if self.mode == "live":
            self.spec.require_verified(*self.case_search_endpoints)

    @abstractmethod
    def search_case(
        self, query: CaseQuery, session_state: dict | None = None
    ) -> tuple[dict, dict]:
        """Return (result, session_state_to_keep)."""


class ECourtsDistrictAdapter(PortalAdapter):
    name = "ecourts_district"
    case_search_endpoints = ("landing", "captcha_image", "submit_case_no")

    @staticmethod
    def build_form(query: CaseQuery, captcha: str) -> list[tuple[str, str]]:
        # Mirrors submitCaseNo(): serialize(#search_case) followed by the appended fields.
        # case_type and rgyear really are sent twice. Confirm the serialized part from a HAR.
        return [
            ("case_type", query.case_type),
            ("search_case_no", query.case_no),
            ("rgyear", query.year),
            ("case_captcha_code", captcha),
            ("state_code", query.state_code),
            ("dist_code", query.dist_code),
            ("court_complex_code", query.court_complex_code),
            ("est_code", query.est_code),
            ("case_type", query.case_type),
            ("case_no", query.case_no),
            ("rgyear", query.year),
        ]

    def search_case(self, query, session_state=None):
        self.check_allowed()
        resumed = bool(session_state and session_state.get("app_token"))
        if resumed:
            self.client.import_state(session_state)
        else:
            self.client.open_session()

        try:
            return self._submit_with_captcha(query)
        except PortalError:
            if not resumed:
                raise
            # A stored session may have expired. Start one fresh session, then give up.
            log.info("stored session failed; opening a new one")
            self.client.open_session()
            return self._submit_with_captcha(query)

    def _submit_with_captcha(self, query: CaseQuery) -> tuple[dict, dict]:
        route = self.spec.endpoint("submit_case_no").route
        for attempt in range(1, self.max_captcha_attempts + 1):
            answer = self.solver.solve(self.client.captcha_image())
            if not answer:
                continue
            payload = self.client.ajax(route, self.build_form(query, answer))
            status = str(payload.get("status"))
            if status == "1":
                return self._result(query, payload, attempt), self.client.export_state()
            if status == "0":
                log.info("captcha rejected", extra={"attempt": attempt})
                continue
            raise PortalError(
                f"submitCaseNo returned status {payload.get('status')!r}; not a known value"
            )
        raise CaptchaError(f"captcha rejected {self.max_captcha_attempts} times")

    def _result(self, query: CaseQuery, payload: dict, attempts: int) -> dict:
        result = {
            "portal": self.name,
            "mode": self.mode,
            "data_source": self.data_source,
            "fields_verified": self.spec.endpoint("submit_case_no").verified,
            "query": asdict(query),
            "captcha_attempts": attempts,
            "tables": parse_tables(str(payload.get("case_data", ""))),
        }
        if self.data_source == "sandbox:synthetic":
            result["warning"] = SYNTHETIC_WARNING
        return result


ADAPTERS: dict[str, type[PortalAdapter]] = {ECourtsDistrictAdapter.name: ECourtsDistrictAdapter}
