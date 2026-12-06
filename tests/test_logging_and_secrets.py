import io
import json
import logging

from ecourts_api import logging_setup, secret_params
from ecourts_api.logging_setup import JsonFormatter, RedactingFilter, redact


def test_redacts_tokens_cookies_and_captcha_answers():
    text = (
        "POST ?p=x app_token=abc123def&case_captcha_code=Q7X2Z "
        '{"app_token": "zzz999", "cookie": "SESS=1"} Cookie: PHPSESSID=hello'
    )
    out = redact(text)
    for secret in ("abc123def", "Q7X2Z", "zzz999", "SESS=1", "hello"):
        assert secret not in out
    assert "app_token=***" in out


def test_filter_scrubs_message_args_and_extra_fields():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(RedactingFilter())
    logger = logging.getLogger("ecourts_api.test_redaction")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        logger.info("sent %s", "app_token=LEAK1", extra={"body": "case_captcha_code=LEAK2"})
    finally:
        logger.removeHandler(handler)
    line = json.loads(stream.getvalue())
    assert "LEAK1" not in stream.getvalue()
    assert "LEAK2" not in stream.getvalue()
    assert line["message"] == "sent app_token=***"


class FakeSSM:
    def __init__(self):
        self.calls = 0

    def get_parameter(self, Name, WithDecryption):
        self.calls += 1
        assert WithDecryption is True
        return {"Parameter": {"Value": "super-secret-key"}}


def test_ssm_secret_is_cached_and_never_logged(monkeypatch):
    monkeypatch.setenv("SECRETS_PREFIX", "/test/")
    monkeypatch.setattr(secret_params, "_cache", {})
    ssm = FakeSSM()
    assert secret_params.get_secret("captcha_api_key", client=ssm) == "super-secret-key"
    assert secret_params.get_secret("captcha_api_key", client=ssm) == "super-secret-key"
    assert ssm.calls == 1
    assert redact("using key super-secret-key now") == "using key *** now"
    logging_setup._registered_secrets.discard("super-secret-key")
