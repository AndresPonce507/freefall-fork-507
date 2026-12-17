"""Files by voice, with no model: "open the newest download", "show it in Finder". The app does the finding."""

from __future__ import annotations

import re

from .commands import quote

_KIND = (r"downloaded file|download|descarga|pdf|spreadsheet|hoja de calculo|photo|picture|image|foto|imagen|screenshot|captura de pantalla|captura"
         r"|slides|presentacion|video|document|doc|file|documento|archivo")
_NEWEST = (rf"(?:(?:the|my|el|la|mi)\s+)?(?:(?P<adj>newest|latest|most recent|last|ultim[oa])\s+(?P<k1>{_KIND})s?"
           rf"|(?P<k2>{_KIND})s?\s+mas reciente)")
_OPEN = re.compile(rf"^(?:open|pull up|bring up|abre|abreme|abrir)\s+{_NEWEST}$")
_REVEAL = re.compile(rf"^(?:show|reveal|display|muestra|muestrame)\s+(?:me\s+)?(?:(?P<it>it|that)|{_NEWEST})\s+(?:in|en)\s+(?:the\s+|el\s+)?finder$")
_CANON = {"downloaded file": "download", "descarga": "download", "picture": "photo", "image": "photo", "foto": "photo", "imagen": "photo",
          "captura de pantalla": "screenshot", "captura": "screenshot", "hoja de calculo": "spreadsheet", "presentacion": "slides",
          "doc": "document", "documento": "document", "file": "download", "archivo": "download"}
_PLACES = {"document", "doc", "documento", "file", "archivo"}


def lines(words: str) -> tuple[str, ...] | None:
    """`words`: the request, lower case with punctuation gone. The open line, or None when it is not a file request."""
    if m := _OPEN.match(words):
        return ("open " + quote(f"newest {kind}"),) if (kind := _kind(m)) else None
    if m := _REVEAL.match(words):
        if m["it"]:
            return ("open " + quote("reveal it"),)
        return ("open " + quote(f"reveal newest {kind}"),) if (kind := _kind(m)) else None
    return None


def _kind(m: re.Match[str]) -> str | None:
    """The kind said; None for "the last file", which is a place in a list that Claude has to count."""
    said = m["k1"] or m["k2"]
    return None if said in _PLACES and m["adj"] in ("last", "ultimo", "ultima") else _CANON.get(said, said)
