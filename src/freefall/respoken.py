"""The ways his words may name a control: the request as he said it, and the same request without its verb."""

from __future__ import annotations

# reflex imports this module: its names are read when called, never at import
from . import reflex


def forms(target: reflex._Phrase, words: str, app: str | None) -> list[reflex._Phrase]:
    return list(dict.fromkeys((target, reflex._phrase(words))))
