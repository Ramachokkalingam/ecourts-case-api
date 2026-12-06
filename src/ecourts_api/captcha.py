"""Captcha solvers. The adapter only needs ``solve(image_bytes) -> str``."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol


class CaptchaSolver(Protocol):
    def solve(self, image: bytes) -> str: ...


class DdddocrSolver:
    """Local OCR with ddddocr. Accuracy on securimage is unmeasured: log your hit rate."""

    def __init__(self):
        try:
            import ddddocr
        except ImportError as exc:  # pragma: no cover - depends on optional extra
            raise RuntimeError("install the captcha extra: pip install '.[captcha]'") from exc
        self._ocr = ddddocr.DdddOcr(show_ad=False)

    def solve(self, image: bytes) -> str:
        return self._ocr.classification(image).strip()


class ManualSolver:
    """Saves the image and asks a person. Used by the probe CLI while exploring."""

    def __init__(self, save_to: str | Path = "captcha.png"):
        self.path = Path(save_to)

    def solve(self, image: bytes) -> str:
        self.path.write_bytes(image)
        return input(f"Open {self.path} and type the captcha: ").strip()


class FixedSolver:
    """Returns the same answer every time. For sandbox mode and tests only."""

    def __init__(self, answer: str = "sandbox"):
        self.answer = answer

    def solve(self, image: bytes) -> str:
        return self.answer


def build_solver(name: str) -> CaptchaSolver:
    if name == "ddddocr":
        return DdddocrSolver()
    if name == "manual":
        return ManualSolver()
    if name in ("fixed", "none"):
        return FixedSolver()
    raise ValueError(f"unknown captcha solver {name!r}")
