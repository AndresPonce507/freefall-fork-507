"""What the guard says about one command."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Verdict:
    action: str  # allow | confirm | deny
    reason: str = ""
    risk: float | None = None  # normalized 0..1
    decision_ms: float | None = None
    backend: str = ""
    auto: bool = False  # goes ahead by itself after a short countdown unless he stops it


def allow() -> Verdict:
    return Verdict("allow", backend="offline")


def ask(reason: str, auto: bool = False) -> Verdict:
    return Verdict("confirm", reason, backend="offline", auto=auto)
