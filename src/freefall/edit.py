"""Edit by voice: "change Tuesday to Wednesday", "scratch that", "no I meant Saturday"; and "read it back".

A change is a word picked in the field he is in and typed over: `select "Tuesday"` then `type "Wednesday"`. A scratch or a fix is for the
piece typed last (the newest line the Mac did, within FOR_S): `select last "piece"` takes it only while the field still ends with it, then it is
deleted or typed again. Anything else, or a field the Mac cannot select in, goes to Claude as before.
"""
from __future__ import annotations

import re
from collections.abc import Sequence

from .commands import MAX_OPEN_CHARS, Command, parse_line

FOR_S = 30.0  # the typed piece can be taken back for this long
_WORDS = r"([\w'’:.-]+(?:\s+[\w'’:.-]+){0,2})"
_CHANGE = re.compile(rf"^(?:(?:change|replace)\s+{_WORDS}\s+(?:to|with|by)|(?:cambia|cambiar|reemplaza|reemplazar)\s+{_WORDS}\s+(?:por|con))\s+{_WORDS}$", re.IGNORECASE)
_NOT_A_WORD = re.compile(r"^(?:the|a|an|my|your|his|her|this|that|it|these|those|el|la|los|las|mi|tu|este|esta)\b|\b(?:and|then|in|on|into|for|from|at|about|so|if|y|en)\b", re.IGNORECASE)
_SCRATCH = re.compile(r"^(?:(?:scratch|strike|erase|delete)\s+that|(?:borra|elimina|quita)\s+eso)$", re.IGNORECASE)
_READ_BACK = re.compile(r"^(?:read\s+(?:it|my\s+draft|the\s+draft)\s+back|lee(?:me)?lo)$", re.IGNORECASE)  # accents are folded away: léelo
_MEANT = re.compile(r"^(?:no[,\s]+(?:wait|i\s+meant?|i\s+mean|digo|perd[oó]n)|i\s+meant?|quise\s+decir|digo)[,:\s]+(.{1,60})$", re.IGNORECASE)


def change(text: str) -> tuple[str, str] | None:
    """"change Tuesday to Wednesday" -> ("Tuesday", "Wednesday"): one to three plain words each; a thing ("the volume") or a sentence is a task for Claude."""
    m = _CHANGE.match(text)
    old, new = (m[1] or m[2], m[3]) if m else ("", "")
    if not old or _NOT_A_WORD.search(old) or _NOT_A_WORD.search(new) or old.lower() == new.lower():
        return None
    return old, new


def reads_back(text: str) -> bool:
    """Only the whole sentence: "read it back to Ana" or "léelo y envíalo" is a task for Claude."""
    return _READ_BACK.match(text) is not None


def fix(text: str, acted: Sequence[tuple[float, str, str]], now: float):
    """"scratch that" or "no I meant X" as the lines that take back the piece typed last; None when that is not the newest thing done."""
    from .instant import Intent, _repair  # instant imports this module

    said = _SCRATCH.match(text) or _MEANT.match(text)
    if not said or not acted or now - acted[-1][0] > FOR_S or acted[-1][1] != "type":
        return None
    typed = parse_line(acted[-1][2])
    piece = typed.args["text"] if isinstance(typed, Command) else ""
    if not piece or len(piece) > MAX_OPEN_CHARS or not piece.isprintable():
        return None
    take = Intent("selectlast", text=piece)
    if said.re is _SCRATCH:
        return Intent("seq", parts=(take, Intent("press", keys=("delete",))))
    fixed = _repair(f"{piece} no I meant {said[1]}")
    return Intent("seq", parts=(take, Intent("type", text=fixed))) if fixed and fixed.lower() != piece.lower() else None
