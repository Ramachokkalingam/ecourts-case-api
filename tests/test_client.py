import pytest

from ecourts_api.client import EcourtsClient
from ecourts_api.errors import BlockedError, PortalError
from ecourts_api.sandbox import FakeResponse


class ScriptedSession:
    """Returns queued responses and records what was sent."""

    def __init__(self, responses):
        import requests

        self.responses = list(responses)
        self.calls = []
        self.headers = {}
        self.cookies = requests.cookies.RequestsCookieJar()

    def _next(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        return self.responses.pop(0)

    def get(self, url, **kwargs):
        return self._next("GET", url, **kwargs)

    def post(self, url, data=None, **kwargs):
        return self._next("POST", url, data=data, **kwargs)


def resp(body, status=200, content_type="application/json"):
    data = body.encode() if isinstance(body, str) else body
    return FakeResponse(status, data, {"Content-Type": content_type}, "https://x")


LANDING = '<a href="?p=home/index&app_token=TOKEN1">x</a>'


def make_client(spec, responses, no_sleep):
    session = ScriptedSession(responses)
    return EcourtsClient(spec, session, sleep=no_sleep), session


def test_open_session_reads_token_from_links(spec, no_sleep):
    client, _ = make_client(spec, [resp(LANDING, content_type="text/html")], no_sleep)
    client.open_session()
    assert client.app_token == "TOKEN1"


def test_open_session_prefers_hidden_input(spec, no_sleep):
    html = '<input type="hidden" name="app_token" value="HIDDEN9">' + LANDING
    client, _ = make_client(spec, [resp(html, content_type="text/html")], no_sleep)
    client.open_session()
    assert client.app_token == "HIDDEN9"


def test_missing_token_is_reported_not_guessed(spec, no_sleep):
    client, _ = make_client(spec, [resp("<html></html>", content_type="text/html")], no_sleep)
    with pytest.raises(PortalError, match="no app_token"):
        client.open_session()


def test_ajax_sends_what_the_browser_sends_and_rotates_token(spec, no_sleep):
    client, session = make_client(
        spec,
        [resp(LANDING, content_type="text/html"), resp('{"status": 1, "app_token": "TOKEN2"}')],
        no_sleep,
    )
    client.open_session()
    payload = client.ajax("casestatus/fillDistrict", {"state_code": "26"})

    sent = session.calls[1]
    assert sent["url"] == spec.base_url + "/?p=casestatus/fillDistrict"
    assert sent["data"] == [("state_code", "26"), ("ajax_req", "true"), ("app_token", "TOKEN1")]
    assert sent["headers"]["delimeter"] == "dygg3487rf"
    assert sent["headers"]["D7wf43g"] == "dygg3487rf"
    assert sent["headers"]["X-Requested-With"] == "XMLHttpRequest"
    assert sent["headers"]["Referer"].endswith("?p=casestatus/index")
    assert payload["status"] == 1
    assert client.app_token == "TOKEN2"


def test_token_recovered_from_error_body(spec, no_sleep):
    client, _ = make_client(
        spec,
        [
            resp(LANDING, content_type="text/html"),
            resp("oops#####TOKEN7", content_type="text/html"),
        ],
        no_sleep,
    )
    client.open_session()
    with pytest.raises(PortalError, match="did not return JSON"):
        client.ajax("casestatus/fillDistrict", {"state_code": "1"})
    assert client.app_token == "TOKEN7"


def test_token_recovered_from_json_after_stray_output(spec, no_sleep):
    client, _ = make_client(
        spec,
        [
            resp(LANDING, content_type="text/html"),
            resp('Warning: something<br>{"status":1,"app_token":"TOKEN8"}',
                 content_type="text/html"),
        ],
        no_sleep,
    )
    client.open_session()
    with pytest.raises(PortalError, match="did not return JSON"):
        client.ajax("casestatus/fillDistrict", {"state_code": "1"})
    assert client.app_token == "TOKEN8"


def test_portal_errormsg_is_raised(spec, no_sleep):
    client, _ = make_client(
        spec,
        [
            resp(LANDING, content_type="text/html"),
            resp('{"errormsg": "Invalid Request", "app_token": "T3"}'),
        ],
        no_sleep,
    )
    client.open_session()
    with pytest.raises(PortalError, match="Invalid Request"):
        client.ajax("casestatus/fillDistrict", {"state_code": "1"})
    assert client.app_token == "T3"  # the token still rotates on errors


@pytest.mark.parametrize("status", [403, 429])
def test_blocked_responses(spec, no_sleep, status):
    client, _ = make_client(spec, [resp("denied", status=status, content_type="text/html")],
                            no_sleep)
    with pytest.raises(BlockedError) as err:
        client.open_session()
    assert err.value.http_status == 503


def test_captcha_must_be_an_image(spec, no_sleep):
    client, _ = make_client(spec, [resp("<html>login</html>", content_type="text/html")],
                            no_sleep)
    with pytest.raises(PortalError, match="captcha URL returned text/html"):
        client.captcha_image()


def test_throttle_waits_between_requests(spec):
    waits = []
    times = iter([0.0, 0.0, 0.5, 2.0])
    client = EcourtsClient(
        spec,
        ScriptedSession([resp(LANDING, content_type="text/html")] * 2),
        sleep=waits.append,
        clock=lambda: next(times),
    )
    client.open_session()
    client.open_session()
    assert waits == [pytest.approx(1.5)]


def test_state_round_trip(spec, no_sleep):
    client, session = make_client(spec, [resp(LANDING, content_type="text/html")], no_sleep)
    client.open_session()
    session.cookies.set("SESS", "abc")
    state = client.export_state()

    other, _ = make_client(spec, [], no_sleep)
    other.import_state(state)
    assert other.app_token == "TOKEN1"
    assert other.session.cookies.get("SESS") == "abc"
