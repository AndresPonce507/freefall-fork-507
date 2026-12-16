"""Files by voice, with no model: "open the newest download", "show it in Finder". The app does the finding."""

from __future__ import annotations

import re

from .commands import quote

_KIND = r"(download|downloaded file|pdf|spreadsheet|photo|screenshot|slides|video)s?"
_NEWEST = r"(?:the\s+|my\s+)?(?:newest|latest|most recent|last)\s+" + _KIND
_OPEN = re.compile(rf"^(?:open|pull up|bring up)\s+{_NEWEST}$")
_REVEAL = re.compile(rf"^(?:show|reveal|display)\s+(?:me\s+)?(?:(it|that)|{_NEWEST})\s+in\s+(?:the\s+)?finder$")


def lines(words: str) -> tuple[str, ...] | None:
    """`words`: the request, lower case with punctuation gone. The open line, or None when it is not a file request."""
    if m := _OPEN.match(words):
        return ("open " + quote("newest " + _kind(m[1])),)
    if m := _REVEAL.match(words):
        return ("open " + quote("reveal it" if m[1] else "reveal newest " + _kind(m[2])),)
    return None


def _kind(said: str) -> str:
    return "download" if said.startswith("download") else said
