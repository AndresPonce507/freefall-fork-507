"""Families: rules that answer after the instant grammar finds nothing, one module each, asked in a fixed order.

A family module has `find(said: Said) -> Reflex | None`. It answers a whole sentence or returns None; it does no I/O, keeps no state,
and is O(words + elements). A module that is not written yet is skipped; one that fails to import is an error.
"""
from __future__ import annotations

import functools
from collections.abc import Sequence
from dataclasses import dataclass
from importlib import import_module
from types import ModuleType
from typing import TYPE_CHECKING

from . import refuse
from .elements import ElementTable

if TYPE_CHECKING:
    from .reflex import Reflex

ORDER = ("answers_clock", "answers_math", "mac_facts", "chat_box", "editing", "app_keys", "ordinals", "page_steps", "volume_level", "loose")


@dataclass(frozen=True)
class Said:
    """What he said and what is on screen when he said it."""

    text: str  # as said
    words: str  # lower case, no accents, no punctuation, fillers gone
    table: ElementTable | None = None
    menu: Sequence[dict] = ()
    app: str | None = None
    size: tuple[int, int] | None = None
    pointer: tuple[int, int] | None = None
    last_scroll: tuple | None = None
    now: float | None = None


@functools.cache
def _modules() -> tuple[ModuleType, ...]:
    found = []
    for name in ORDER:
        path = f"{__package__}.{name}"
        try:
            found.append(import_module(path))
        except ModuleNotFoundError as exc:
            if exc.name != path:
                raise
    return tuple(found)


def find(said: Said) -> Reflex | None:
    """The first family's answer, or None; a refused sentence asks none."""
    if refuse.blocks(said.text):
        return None
    return next((r for family in _modules() if (r := family.find(said))), None)
