"""Returns that only add a line, an item or a name: they run at once, with no countdown.

Chat composers, a mail body, Reminders, Calendar, To/Cc and Finder. Each row names the keys, the app and the field;
anything else keeps asking. offline.py has already ruled out a risky or secret field name and money on the page.
"""
from __future__ import annotations

import re
from collections.abc import Callable

from ..elements import EDITABLE, ElementTable
from .words import norm, words_of

RETURN, SHIFT_RETURN = frozenset({"return"}), frozenset({"return", "shift"})
# TypingPlan.chatApps without Messages: there shift+Return is a new line (Slack, WhatsApp, Discord, Claude, ChatGPT).
CHAT_APPS = frozenset({"slack", "whatsapp", "discord", "claude", "chatgpt"})
LIST_APPS = frozenset({"reminders", "recordatorios", "calendar", "calendario"})  # Return saves the item
PEOPLE_APPS = frozenset({"mail", "messages", "mensajes"})  # Return in To/Cc makes the recipient
MAIL_PAGES = frozenset({"gmail", "outlook"})
RECIPIENTS = frozenset({"to", "cc", "bcc", "para"})
ADDRESS_BOXES = frozenset({"address", "url", "omnibox", "location", "direccion"})  # an address bar opens what is typed: it keeps asking
POPUP_ROWS = frozenset({"AXRow", "AXCell", "AXStaticText", "AXMenuItem"})  # what a search box's suggestion list is made of
FINDER_FIELDS = frozenset({"AXRow", "AXCell", "AXStaticText", "AXTextField"})  # Return renames; the client lists no sheet, only its buttons


def _names(f: dict) -> set[str]:
    return {re.sub(r"\W+", " ", norm(v)).strip() for k in ("title", "label", "placeholder") if isinstance(v := f.get(k), str)}


def free_return(f: dict, keys: set[str], app: str, table: ElementTable, calm: Callable[[dict], bool]) -> bool:
    """`keys` pressed in field `f` of `app` (compact name) only add a line, an item or a name. `calm(el)`: its name is not risky."""
    role, names = f.get("role"), _names(f)
    if f.get("given") or not table.elements:  # a name Claude gave is no listed field
        return False
    if app in CHAT_APPS:
        return keys == SHIFT_RETURN and role == "AXTextArea"  # a one-line field submits on Enter, shift or not
    if keys in (RETURN, SHIFT_RETURN) and role == "AXTextArea" and names == {"message body"}:
        return app == "mail" or bool(MAIL_PAGES & words_of([table.title]))
    # A listed Send, OK, Replace or Invite may be a sheet's default button; a cut list may hide one.
    quiet = keys == RETURN and not table.truncated and all(calm(e) for e in table.elements.values() if e.get("role") in ("AXButton", "AXMenuButton", "AXPopUpButton"))
    if app in LIST_APPS:
        return quiet and role == "AXTextField"
    if app in PEOPLE_APPS:
        return quiet and role in ("AXTextField", "AXComboBox") and bool(names & RECIPIENTS)
    return quiet and app == "finder" and role in FINDER_FIELDS


def _holds(outer: dict, inner: dict) -> bool:
    return outer["x"] <= inner["x"] and inner["x"] + inner["w"] <= outer["x"] + outer["w"] and outer["y"] <= inner["y"] and inner["y"] + inner["h"] <= outer["y"] + outer["h"]


def aside_search(focus: dict, box: dict, quiet: Callable[[dict], bool]) -> bool:
    """After Return in the search `box`, the newest list puts the cursor in `focus`: the page holding the box, or one of the box's own
    suggestion rows (under it, inside its width, within 8 box heights). Any text box, address bar or unquiet name is another place."""
    role = focus.get("role")
    if role in EDITABLE or not quiet(focus) or ADDRESS_BOXES & words_of([v for k in ("title", "label", "placeholder", "id") if isinstance(v := box.get(k), str)]):
        return False
    below = focus["y"] - box["y"] - box["h"]
    return (role == "AXWebArea" and _holds(focus, box)) or (role in POPUP_ROWS and -2 <= below <= 8 * box["h"] and box["x"] - 4 <= focus["x"]
                                   and focus["x"] + focus["w"] <= box["x"] + box["w"] + 4)
