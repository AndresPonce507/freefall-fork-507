"""Closing or quitting asks (a plain question, no countdown) when work would be lost and macOS shows no save dialog.

A call, a running terminal, a window marked as edited, or words typed in a chat or browser box. Every way to close
is judged by what it closes (a quit, a window or a tab); an app the guard cannot name stays silent, as before.
The guard cannot see an unfocused box, a page the list leaves out, or a draft in another window.
"""
from __future__ import annotations

import re
from collections.abc import Sequence

from ..commands import Command
from ..elements import ACTIONABLE, TEXT_ROLES, ElementTable
from .offline import (
    BROWSERS,
    LABELS,
    Verdict,
    _ask,
    _compact,
    _fires,
    _hits,
    _is_search,
    _smallest,
    _strings,
    _terminal,
    fired_names,
    plain_keys,
)
from .words import norm, words_of

KEYS = (({"cmd", "q"}, "quit"), ({"cmd", "option", "q"}, "quit"), ({"cmd", "option", "w"}, "window"),
        ({"cmd", "shift", "w"}, "window"), ({"cmd", "w"}, "tab"))
NAMES = ((re.compile(r"(quit|salir)\b"), "quit"), (re.compile(r"(close|cerrar) (window|all|ventana|todo|todas)\b"), "window"),
         (re.compile(r"(close|cerrar) (tab|pestana)\b"), "tab"))
PRESSED = frozenset({"AXMenuItem", "AXButton", "AXMenuButton", "AXMenuBarItem"})
SAFE = frozenset({"mail", "notes", "textedit", "pages", "numbers", "keynote", "preview", "finder", "systemsettings", "systempreferences",
                  "correo", "notas", "vistaprevia", "ajustesdelsistema", "configuraciondelsistema"})  # they save or ask on their own
CALLS = ("facetime", "zoom", "teams", "webex")
CALL_TITLE = re.compile(r"\bgoogle meet\b|\bmeet\W+[a-z]{3}-[a-z]{4}-[a-z]{3}\b|\bzoom meeting\b|\bmicrosoft teams\b|\bwebex\b", re.IGNORECASE)
CALL_WORDS = re.compile(r"\b(call|llamada|videollamada)\b", re.IGNORECASE)
CODE = frozenset({"code", "visualstudiocode", "vscode", "codeinsiders", "cursor", "vscodium"})  # a terminal inside: the editor's tab is not it
TEXTY = ("claude", "chatgpt", "messages", "whatsapp", "telegram", "discord")
EDITED = re.compile(r"(?:^|\s[-–—]\s)(?:edited|editado)(?:\s[-–—]\s.*)?$|^\s*[*•●]|[*•●]\s*$", re.IGNORECASE)
ADDRESSES = frozenset({"address", "url", "direccion"})


def _kind(name: str, menu: bool = False) -> str | None:
    """What a name closes: the app (quit), a window or a tab. A bare Close is a menu's cmd+w; the red button closes the window."""
    text = " ".join(re.findall(r"[a-z0-9]+", norm(name)))
    if kind := next((k for p, k in NAMES if p.match(text)), None):
        return kind
    return "window" if text in ("close button", "cerrar boton") else "tab" if menu and text in ("close", "cerrar") else None


def _of_element(el: dict) -> str | None:
    if el.get("role") not in PRESSED:
        return None
    return next((k for n in _strings(el, (*LABELS, "id")) if (k := _kind(n, el["role"] == "AXMenuItem"))), None)


def _of_keys(keys: set[str], menu: Sequence[dict]) -> str | None:
    return next((k for combo, k in KEYS if _fires(combo, keys)), None) or next((k for n in fired_names(keys, menu) if (k := _kind(n, True))), None)


def _of_click(cmd: Command, table: ElementTable | None) -> str | None:
    at = _smallest([e for e in _hits(table, cmd.args["x"], cmd.args["y"]) if e.get("role") in ACTIONABLE])
    return next((k for e in at if (k := _of_element(e))), None) or _kind(cmd.args.get("name") or "")


def _closes(cmd: Command, table: ElementTable | None, menu: Sequence[dict]) -> str | None:
    """"quit", "window" or "tab" when `cmd` closes one: the keys, a menu run or item, a listed button or a click named so."""
    if cmd.verb == "press":
        return _of_keys(plain_keys(cmd.args["keys"]), menu)
    if cmd.verb == "menu_run":
        return _kind(cmd.args["text"].split(">")[-1], True)
    if cmd.verb == "el_press":
        return _of_element(cmd.args.get("element") or {})
    return _of_click(cmd, table) if cmd.verb in ("click", "double") else None


def _call(app: str, title: str) -> bool:
    if any(c in app for c in CALLS):
        return True
    return bool(CALL_TITLE.search(title) if app in BROWSERS else app.startswith("whatsapp") and CALL_WORDS.search(title))


def _bar(field: dict, app: str) -> bool:
    """A search box or address bar: words in it are no work."""
    return _is_search(field, app) or bool(words_of(_strings(field, (*LABELS, "id"))) & ADDRESSES)


def _has_text(field: dict) -> bool:
    value = str(field.get("value") or "").strip()
    return bool(value) and value != str(field.get("placeholder") or "").strip()


def _unsent(app: str, table: ElementTable | None, after: Command | None) -> bool:
    """Words in the focused box (the list may be older than the last typing, so a `type` just before counts too)."""
    typed = bool(after and after.verb in ("type", "el_type") and str(after.args.get("text", "")).strip())
    into = (after.args.get("element") or after.args.get("into")) if typed and after else None
    fields = [into] if into else [e for e in (table.elements.values() if table is not None else ()) if e.get("focused") and e["role"] in TEXT_ROLES]
    return any(not _bar(f, app) and (typed or _has_text(f)) for f in fields or [{}])


def _lost(kind: str, app: str, table: ElementTable | None, after: Command | None) -> str:
    title = table.title if table is not None else ""  # an empty list is falsy, its title still counts
    checks = (
        (app in SAFE, ""),
        (_call(app, title), "it would end the call"),
        (_terminal(app) or app in CODE and kind != "tab", "it would stop what is running in the terminal"),
        (bool(EDITED.search(title)), "this window has changes that are not saved"),
        ((app in BROWSERS or app.startswith(TEXTY)) and _unsent(app, table, after), "words typed here would be lost"),
    )
    return next((why for hit, why in checks if hit), "")


def close_verdict(cmd: Command, *, app: str | None, table: ElementTable | None, after: Command | None,
                  menu: Sequence[dict] = ()) -> Verdict | None:
    """Asks, with no countdown, when a close or quit would lose work; None for everything else."""
    kind = _closes(cmd, table, menu)
    if not (kind and app):
        return None
    why = _lost(kind, _compact(app), table, after)
    return _ask(why) if why else None
