from __future__ import annotations

import copy

import pytest
import yaml

from ecourts_api.registry import load_portal
from ecourts_api.sandbox import FixtureSession, packaged_fixture_dir


@pytest.fixture
def spec():
    return load_portal("ecourts_district")


@pytest.fixture
def verified_spec(tmp_path):
    """A copy of the real spec with the case-search endpoints marked verified.

    Only for testing live-mode code paths offline. Never ship a spec edited like this.
    """
    from importlib import resources

    raw = yaml.safe_load(
        resources.files("ecourts_api").joinpath("portals/ecourts_district.yaml").read_text()
    )
    raw = copy.deepcopy(raw)
    for eid in ("landing", "captcha_image", "submit_case_no"):
        raw["endpoints"][eid]["status"] = "verified"
    path = tmp_path / "verified.yaml"
    path.write_text(yaml.safe_dump(raw))
    return load_portal(path=path)


@pytest.fixture
def fixture_dir():
    return packaged_fixture_dir("ecourts_district")


@pytest.fixture
def fixture_session(fixture_dir):
    return FixtureSession(fixture_dir)


@pytest.fixture
def no_sleep():
    return lambda _seconds: None
