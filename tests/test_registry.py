import pytest

from ecourts_api.errors import PendingCaptureError
from ecourts_api.registry import Status, load_portal


def test_packaged_spec_loads(spec):
    assert spec.base_url == "https://services.ecourts.gov.in/ecourtindia_v6"
    assert spec.ajax_headers == {"delimeter": "dygg3487rf", "D7wf43g": "dygg3487rf"}
    assert {"landing", "captcha_image", "submit_case_no"} <= set(spec.endpoints)


def test_nothing_is_verified_until_captured(spec):
    # Guards against flipping a status without the evidence that should come with it.
    assert all(ep.status is Status.PENDING for ep in spec.endpoints.values())


def test_require_verified_lists_every_pending_endpoint(spec):
    with pytest.raises(PendingCaptureError) as err:
        spec.require_verified("landing", "submit_case_no")
    assert err.value.endpoint_ids == ["landing", "submit_case_no"]
    assert err.value.http_status == 501


def test_verified_endpoints_pass(verified_spec):
    verified_spec.require_verified("landing", "captcha_image", "submit_case_no")


def test_unknown_endpoint_is_an_error(spec):
    with pytest.raises(KeyError):
        spec.endpoint("does_not_exist")


@pytest.mark.parametrize(
    "bad, message",
    [
        ({"method": "GET", "route": "x", "status": "probably_fine"}, "status must be one of"),
        ({"method": "PUT", "route": "x", "status": "verified"}, "method must be GET or POST"),
        ({"method": "GET", "status": "verified"}, "route is required"),
    ],
)
def test_spec_validation_is_strict(tmp_path, bad, message):
    path = tmp_path / "bad.yaml"
    import yaml

    path.write_text(
        yaml.safe_dump(
            {"name": "t", "base_url": "https://x", "landing_route": "a", "endpoints": {"e": bad}}
        )
    )
    with pytest.raises(ValueError, match=message):
        load_portal(path=path)
