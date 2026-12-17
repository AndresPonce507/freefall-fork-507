"""A request split into the steps he said one after another ("open Notes then make a note")."""
from __future__ import annotations

import re

from . import instant

_CLAUSE_BREAK = re.compile(r"\s*(?:;|,?\s*\b(?:and\s+)?then\b)\s*", re.IGNORECASE)
_CONDITION = re.compile(r"\b(?:if|when|whenever|unless|until|once|after|before|while|don.?t|do not|never)\b", re.IGNORECASE)
_ASKS_TAB = re.compile(r"(?:open |abre )?(?:a |una )?(?:new tab|nueva pesta[ñn]a|pesta[ñn]a nueva)")


def clauses(text: str) -> list[str]:
    """Split a request at "then" and ";": "open Notes then make a note" -> two clauses.

    A request with a condition ("if", "until", "don't"...) stays whole: its command never runs alone.
    """
    from .reflex import _norm  # reflex imports this module

    if _CONDITION.search(text):
        return [text.strip()] if text.strip() else []
    parts = (part.strip() for part in _CLAUSE_BREAK.split(text))
    said = [part for part in parts if part]
    return [_in_new_tab(part) if i and _ASKS_TAB.fullmatch(_norm(said[i - 1])) else part for i, part in enumerate(said)]


def _in_new_tab(part: str) -> str:
    """"New tab, then go to youtube": a site he names next opens there, never in a tab that shows it already."""
    opens = re.sub(r"^(?:go to|ve a|ir a)\s+", "open ", part, flags=re.IGNORECASE)
    return opens if instant.match(opens) else part
