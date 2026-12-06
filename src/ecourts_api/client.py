"""Low-level replay of the portal's browser requests.

What the browser does (from the portal's JavaScript), and what this client copies:

1. GET the case status page. The server sets a session cookie and puts an
   app_token in the page.
2. GET the securimage captcha image with the same cookie.
3. POST to ``{base}/?p=<route>`` with the form fields plus ``ajax_req=true`` and
   the current ``app_token``, sending two custom headers.
4. Every JSON response carries a new app_token. The next POST must use it.

The client never decides whether a response *means* something. It returns the
raw payload and leaves interpretation to the adapter, which checks the registry.
"""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable, Iterable
from urllib.parse import urlsplit

import requests

from .errors import BlockedError, PortalError
from .parsing import extract_token
from .registry import PortalSpec

log = logging.getLogger(__name__)

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)

FormData = dict[str, str] | Iterable[tuple[str, str]]


class EcourtsClient:
    def __init__(
        self,
        spec: PortalSpec,
        session: requests.Session | None = None,
        *,
        user_agent: str = DEFAULT_USER_AGENT,
        timeout: tuple[float, float] = (5.0, 20.0),
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.spec = spec
        self.session = session if session is not None else requests.Session()
        self.timeout = timeout
        self._sleep = sleep
        self._clock = clock
        self._last_request_at: float | None = None
        self.app_token: str | None = None

        parts = urlsplit(spec.base_url)
        self.origin = f"{parts.scheme}://{parts.netloc}"
        self.landing_url = self.url(spec.landing_route)
        self.session.headers.update(
            {
                "User-Agent": user_agent,
                "Accept-Language": "en-IN,en;q=0.9",
            }
        )

    # ---- helpers -----------------------------------------------------------

    def url(self, route: str) -> str:
        return f"{self.spec.base_url}/?p={route}"

    def _throttle(self) -> None:
        """Keep at least min_interval_s between requests. Be gentle with public infra."""
        now = self._clock()
        if self._last_request_at is not None:
            wait = self.spec.min_interval_s - (now - self._last_request_at)
            if wait > 0:
                self._sleep(wait)
        self._last_request_at = self._clock()

    def _check_blocked(self, resp) -> None:
        if resp.status_code in (403, 429):
            raise BlockedError(
                f"portal answered {resp.status_code}; try a slower rate or a different IP"
            )
        if resp.status_code >= 500:
            raise PortalError(f"portal answered {resp.status_code}")

    # ---- the flow ----------------------------------------------------------

    def open_session(self) -> str:
        """Load the landing page, keep its cookie, and read the first app_token."""
        self._throttle()
        resp = self.session.get(self.landing_url, timeout=self.timeout)
        self._check_blocked(resp)
        token = extract_token(resp.text, self.spec.token_name)
        if not token:
            raise PortalError("landing page had no app_token; the page layout may have changed")
        self.app_token = token
        log.info("session opened", extra={"portal": self.spec.name})
        return resp.text

    def captcha_image(self) -> bytes:
        self._throttle()
        # The page appends a random number so the browser does not cache the image.
        url = f"{self.spec.base_url}/{self.spec.captcha_image_path}?{random.random()}"
        resp = self.session.get(url, headers={"Referer": self.landing_url}, timeout=self.timeout)
        self._check_blocked(resp)
        content_type = resp.headers.get("Content-Type", "")
        if not content_type.startswith("image/"):
            raise PortalError(f"captcha URL returned {content_type or 'no content type'}")
        return resp.content

    def ajax(self, route: str, fields: FormData) -> dict:
        """POST like components.js ajaxCall() does, and rotate the app_token."""
        if not self.app_token:
            raise PortalError("no app_token; call open_session() first")
        body = list(fields.items()) if isinstance(fields, dict) else list(fields)
        body += [("ajax_req", "true"), (self.spec.token_name, self.app_token)]
        headers = {
            **self.spec.ajax_headers,
            "X-Requested-With": "XMLHttpRequest",
            "Referer": self.landing_url,
            "Origin": self.origin,
        }
        self._throttle()
        resp = self.session.post(self.url(route), data=body, headers=headers, timeout=self.timeout)
        self._check_blocked(resp)

        try:
            payload = resp.json()
        except ValueError:
            self._recover_token_from_error(resp.text)
            raise PortalError(f"{route} did not return JSON") from None
        if not isinstance(payload, dict):
            raise PortalError(f"{route} returned JSON that is not an object")

        new_token = payload.get(self.spec.token_name)
        if new_token:
            self.app_token = str(new_token)
        errormsg = payload.get("errormsg")
        if errormsg:
            raise PortalError(f"{route}: portal error: {errormsg}")
        return payload

    def _recover_token_from_error(self, text: str) -> None:
        """Copy ajaxCall()'s error branch: the body was not valid JSON, but may hold a token.

        1. Text after the '#####' separator.
        2. Otherwise, the value after '"app_token":"' up to '"}' (JSON preceded by
           stray output, for example a PHP warning).
        """
        parts = text.split(self.spec.token_error_separator)
        if len(parts) > 1 and parts[1].strip().isalnum():
            self.app_token = parts[1].strip()
            return
        marker = f'"{self.spec.token_name}":"'
        if marker in text:
            candidate = text.split(marker, 1)[1].split('"}', 1)[0]
            if candidate.isalnum():
                self.app_token = candidate

    # ---- state, so a stateless Lambda can resume a session -------------------

    def export_state(self) -> dict:
        return {
            "app_token": self.app_token,
            "cookies": requests.utils.dict_from_cookiejar(self.session.cookies),
        }

    def import_state(self, state: dict) -> None:
        self.app_token = state.get("app_token")
        for name, value in (state.get("cookies") or {}).items():
            self.session.cookies.set(name, value)
