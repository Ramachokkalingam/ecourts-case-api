"""Errors that map to HTTP status codes in the Lambda handler."""

from __future__ import annotations


class IntegrationError(Exception):
    """Base class. Subclasses set the HTTP status the API returns."""

    http_status = 502
    code = "integration_error"

    def details(self) -> dict:
        return {}


class ValidationError(IntegrationError):
    http_status = 400
    code = "bad_request"


class PendingCaptureError(IntegrationError):
    """An endpoint's response shape has not been confirmed from a real capture.

    The API answers 501 instead of returning data it cannot stand behind.
    """

    http_status = 501
    code = "pending_capture"

    def __init__(self, endpoint_ids):
        self.endpoint_ids = list(endpoint_ids)
        super().__init__(
            "Response shape not verified for: " + ", ".join(self.endpoint_ids)
        )

    def details(self) -> dict:
        return {"pending_endpoints": self.endpoint_ids}


class BlockedError(IntegrationError):
    """The portal refused us (403/429 or a WAF page).

    More code rarely fixes this. It usually means a different IP, a slower
    request rate, or a header the browser sends that we do not.
    """

    http_status = 503
    code = "blocked_by_portal"


class CaptchaError(IntegrationError):
    code = "captcha_failed"


class PortalError(IntegrationError):
    """The portal answered, but not in a way we recognise."""

    code = "portal_error"
