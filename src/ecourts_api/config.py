"""Settings come from environment variables, so the same code runs locally and on Lambda."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    mode: str = "sandbox"  # sandbox | live
    portal: str = "ecourts_district"
    captcha_solver: str = "fixed"  # fixed | ddddocr | manual
    session_table: str | None = None  # DynamoDB table; None means in-memory
    pdf_bucket: str | None = None
    fixtures_dir: str | None = None  # None means the fixtures shipped in the package
    session_ttl_s: int = 600
    max_captcha_attempts: int = 3
    log_level: str = "INFO"

    @classmethod
    def from_env(cls, env: dict | None = None) -> Settings:
        env = os.environ if env is None else env
        mode = env.get("MODE", "sandbox").strip().lower()
        if mode not in ("sandbox", "live"):
            raise ValueError(f"MODE must be sandbox or live, got {mode!r}")
        default_solver = "ddddocr" if mode == "live" else "fixed"
        return cls(
            mode=mode,
            portal=env.get("PORTAL", "ecourts_district"),
            captcha_solver=env.get("CAPTCHA_SOLVER", default_solver),
            session_table=env.get("SESSION_TABLE") or None,
            pdf_bucket=env.get("PDF_BUCKET") or None,
            fixtures_dir=env.get("FIXTURES_DIR") or None,
            session_ttl_s=int(env.get("SESSION_TTL_S", "600")),
            max_captcha_attempts=int(env.get("MAX_CAPTCHA_ATTEMPTS", "3")),
            log_level=env.get("LOG_LEVEL", "INFO").upper(),
        )
