"""JSON logs for CloudWatch, with secrets scrubbed before anything is written.

Tokens, cookies, captcha answers and API keys are removed from the message,
its arguments and any extra fields. Values loaded from SSM are registered
here too, so they are masked wherever they appear.
"""

from __future__ import annotations

import json
import logging
import re

MASK = "***"

_KV = re.compile(
    r"(?i)\b(app_token|[a-z_]*captcha_code|phpsessid|[a-z_]*sessid|api[_-]?key|password)"
    r"=([^&\s\"']+)"
)
_JSON = re.compile(
    r"(?i)\"(app_token|[a-z_]*captcha_code|cookie|authorization|x-api-key|api_key)\""
    r"\s*:\s*\"[^\"]*\""
)
_HEADER = re.compile(r"(?i)\b(cookie|set-cookie|authorization|x-api-key)\s*:\s*[^\n\r]+")

_registered_secrets: set[str] = set()

_STANDARD_ATTRS = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {
    "message",
    "asctime",
}


def register_secret(value: str | None) -> None:
    if value and len(value) >= 4:
        _registered_secrets.add(value)


def redact(text: str) -> str:
    for secret in _registered_secrets:
        text = text.replace(secret, MASK)
    text = _KV.sub(lambda m: f"{m.group(1)}={MASK}", text)
    text = _JSON.sub(lambda m: f'"{m.group(1)}": "{MASK}"', text)
    text = _HEADER.sub(lambda m: f"{m.group(1)}: {MASK}", text)
    return text


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = ()
        for key, value in list(vars(record).items()):
            if key not in _STANDARD_ATTRS and isinstance(value, str):
                setattr(record, key, redact(value))
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key, value in vars(record).items():
            if key not in _STANDARD_ATTRS and not key.startswith("_"):
                payload[key] = value
        if record.exc_info:
            payload["exception"] = redact(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


def configure(level: str = "INFO") -> None:
    """Attach JSON formatting and redaction to the root handlers, once each.

    Lambda installs its own root handler, so we decorate it instead of adding a
    second one (which would print every line twice).
    """
    root = logging.getLogger()
    root.setLevel(level)
    if not root.handlers:
        root.addHandler(logging.StreamHandler())
    for handler in root.handlers:
        if getattr(handler, "_ecourts", False):
            continue
        handler.setFormatter(JsonFormatter())
        handler.addFilter(RedactingFilter())
        handler._ecourts = True
    # Never let urllib3 log request bodies or headers.
    logging.getLogger("urllib3").setLevel(logging.WARNING)
