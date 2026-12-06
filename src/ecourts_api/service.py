"""Wires settings, registry, client, solver and session store into one case service."""

from __future__ import annotations

import logging
import time

import requests

from .adapter import ADAPTERS, CaseQuery
from .captcha import CaptchaSolver, build_solver
from .client import EcourtsClient
from .config import Settings
from .registry import PortalSpec, load_portal
from .sandbox import FixtureSession, packaged_fixture_dir
from .storage import DynamoSessionStore, MemorySessionStore

log = logging.getLogger(__name__)


class CaseService:
    def __init__(
        self,
        settings: Settings,
        *,
        spec: PortalSpec | None = None,
        session_store=None,
        solver: CaptchaSolver | None = None,
        http_session_factory=None,
        sleep=None,
    ):
        self.settings = settings
        self.spec = spec or load_portal(settings.portal)
        if session_store is None:
            session_store = (
                DynamoSessionStore(settings.session_table)
                if settings.session_table
                else MemorySessionStore()
            )
        self.session_store = session_store
        self._solver = solver
        self._http_session_factory = http_session_factory
        self._sleep = sleep
        self.session_key = f"session#{self.spec.name}"

    @property
    def solver(self) -> CaptchaSolver:
        if self._solver is None:  # built lazily: ddddocr loads a model
            self._solver = build_solver(self.settings.captcha_solver)
        return self._solver

    def _http_session(self):
        if self._http_session_factory is not None:
            return self._http_session_factory()
        if self.settings.mode == "sandbox":
            fixture_dir = self.settings.fixtures_dir or packaged_fixture_dir(self.spec.name)
            return FixtureSession(fixture_dir)
        return requests.Session()

    def _new_adapter(self):
        http = self._http_session()
        if self.settings.mode == "sandbox":
            data_source = f"sandbox:{getattr(http, 'source', 'unknown')}"
        else:
            data_source = "live"
        # Throttle only against the real portal; fixtures need no politeness.
        if self.settings.mode == "sandbox":
            sleep = lambda _s: None  # noqa: E731
        else:
            sleep = self._sleep or time.sleep
        client = EcourtsClient(self.spec, http, sleep=sleep)
        adapter_cls = ADAPTERS[self.spec.name]
        return adapter_cls(
            self.spec,
            client,
            self.solver,
            mode=self.settings.mode,
            data_source=data_source,
            max_captcha_attempts=self.settings.max_captcha_attempts,
        )

    def search(self, query: CaseQuery) -> dict:
        live = self.settings.mode == "live"
        if live:
            # Check the registry before building anything: the OCR model, the HTTP
            # session and the DynamoDB read are all wasted work on a flow we will refuse.
            self.spec.require_verified(*ADAPTERS[self.spec.name].case_search_endpoints)
        adapter = self._new_adapter()
        state = self.session_store.get(self.session_key) if live else None
        result, new_state = adapter.search_case(query, session_state=state)
        if live and not self.session_store.put(
            self.session_key, new_state, self.settings.session_ttl_s
        ):
            log.info("another invocation updated the session first; keeping theirs")
        return result

    def endpoint_report(self) -> dict:
        return {
            "portal": self.spec.name,
            "display_name": self.spec.display_name,
            "mode": self.settings.mode,
            "endpoints": self.spec.status_report(),
        }
