"""A search by voice: the words to search for, and the one search field on screen they are typed into."""

from __future__ import annotations

import re
from collections.abc import Sequence

# reflex imports this module: its names are read when called, never at import
from . import reflex
from .commands import element_name, parse_line, quote
from .elements import TEXT_ROLES, ElementTable
from .safety.offline import offline_verdict

MAX_SEARCH_WORDS = 6
SEARCH_ROLES = frozenset({"AXSearchField"})
_PLACE = re.compile(r"^(.+?)\s+in\s+(my\s+)?(\w+(?:\s\w+)?)$", re.IGNORECASE)
_PLAIN_QUERY = re.compile(r"\w+(?:[ '\-]\w+)*")  # words only: no address, no scheme


def _without_place(query: str, app: str | None) -> str:
    """"dune in my notes" -> "dune": the app he names is where the field is, not part of the search; "in Mail" only in Mail."""
    place = _PLACE.match(query)
    return place[1] if place and (place[2] or reflex._norm(place[3]) == reflex._norm(app or "")) else query


def _search_query(words: str) -> str | None:
    match = reflex._SEARCH_QUERY.match(words)
    if match is None:
        return None
    query = match.group(1)
    if len(query.split()) > MAX_SEARCH_WORDS or reflex._SEARCH_PRONOUN.search(query):
        return None
    return query


def _search_field(table: ElementTable | None, query: str | None, app: str | None = None, menu: Sequence[dict] = ()) -> reflex.Reflex | None:
    """Focus the one search field on screen, or type the query into it."""
    field = _only_search_field(table)
    if field is None:
        return None
    n, el = field
    if el.get("enabled") is False:
        return None
    if query is None:
        return reflex.Reflex((f"focus #{n}",), "element", early=True)
    line = f"type #{n} {quote(query)}"
    return reflex.Reflex((line, *_submit(line, query, table, app, menu)), "element", early=False)


def _submit(line: str, query: str, table: ElementTable | None, app: str | None, menu: Sequence[dict]) -> tuple[str, ...]:
    """Return after a query typed in a browser's bar, so it runs; never for an address, and only when the guard lets Return run without asking.

    Other apps filter as he types, and a Return there would open the top hit.
    """
    if not reflex._in_browser(app) or not _PLAIN_QUERY.fullmatch(query):
        return ()
    typed, enter = parse_line(line, elements=table), parse_line("press return")
    return ("press return",) if offline_verdict(enter, app=app, table=table, after=typed, menu=menu).action == "allow" else ()


def _only_search_field(table: ElementTable | None) -> tuple[int, dict] | None:
    if table is None:
        return None
    fields = [(n, el) for n, el in table.elements.items() if _is_search_field(el)]
    return fields[0] if len(fields) == 1 else None


def _is_search_field(el: dict) -> bool:
    role = el.get("role")
    if role in SEARCH_ROLES:
        return True
    return role in TEXT_ROLES and "search" in reflex._norm(element_name(el)).split()
