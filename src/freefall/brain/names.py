"""Names: a spoken element name bound to one element on the table.

The planner may name a button on a screen that is not there yet. `bind` waits
(bounded) for a table in which exactly one enabled element fits, and returns
the command line for it, e.g. `press #12`.
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass

from ..act.keys import MODIFIERS, parse_combo
from ..commands import (
    MAX_TYPE_CHARS,
    Command,
    Parsed,
    Rejected,
    _unquote,
    element_name,
    element_role,
    quote,
)
from ..elements import (
    ACTIONABLE,
    EDITABLE,
    PROMPT_VALUE_CHARS,
    TEXT_ROLES,
    ElementStore,
    ElementTable,
    cut_text,
)

_QUOTED = r'("(?:[^"\\]|\\.)+")'  # the grammar of commands.py: escapes are read by _unquote
_PRESS = re.compile(rf"(press|focus)\s+(?:([A-Za-z]+)\s+)?{_QUOTED}")
_TYPE = re.compile(rf'type\s+in(?:to)?\s+{_QUOTED}\s+(".*")', re.DOTALL)  # the text keeps its own quotes; it may be empty: refused
_NEAR_MISS = re.compile(r"""in\s+["']""")  # a `type in` that is not `type in "Field" "text"`
_TEXT_THEN_FIELD = re.compile(r'"[^"]*"\s*in(?:to)?\s+"')  # `"hello" in "Subject"`: the field comes after the text
_COUNT = re.compile(r"\s*\(\d+\)\s*$")  # "Inbox (3)": a count in brackets is not part of the name
_TAIL = re.compile(r"[\s\d(){}\[\].,;:!?…–—›»→-]*")  # what may follow a name and still be it: a count, dots, punctuation
_FOLD = str.maketrans({"’": None, "‘": None, "ʼ": None, "'": None, "“": '"', "”": '"', "…": "...",
                       **dict.fromkeys("‐‑‒–—−", "-")})  # the Mac prints "Don’t Save…"; he says "Dont Save..."
_ANY_TAIL = {"AXRow", "AXCell", "AXTextField", "AXTextArea", "AXSearchField", "AXComboBox"}  # named by what they hold
_KEYS = {"return", "enter", "escape", "esc", "tab", "space", "pageup", "pagedown"}  # not "delete", "help", "mute": buttons too


@dataclass(frozen=True)
class Named:
    verb: str  # press | focus | type
    name: str
    role: str | None = None  # the role word the table prints: button, textfield
    text: str = ""  # what `type in` writes, kept exactly


def named(line: str) -> Named | None:
    s = line.strip()
    if m := _TYPE.fullmatch(s):
        return Named("type", _unquote(m[1]), text=_unquote(m[2]))
    if m := _PRESS.fullmatch(s):
        role = (m[2] or "").lower()
        return Named(m[1], _unquote(m[3]), role=None if role in ("", "the", "on") else role)
    return None


def _own_key(n: Named) -> list[str] | None:
    """`press "escape"` or `press "cmd+n"` is the key, not an element called that."""
    combo = parse_combo(n.name) if n.verb == "press" and n.role is None else None
    if combo and (n.name.strip().lower() in _KEYS or (len(combo) > 1 and MODIFIERS.intersection(combo))):
        return combo
    return None


def named_command(verb: str, rest: str, line: str, index: int) -> Parsed | None:
    """A `press "Reply"`, `focus "To"` or `type in "To" "text"` line as a Command.

    `line` is the line as written, tried first so typed text keeps curly quotes
    exactly; `verb rest` is the cleaned line (smart quotes made straight).
    """
    clicked = verb == "click"  # a click names an element, never a key
    if clicked:
        verb, rest = "press", re.sub(r'^on\s+(?=")', "", rest)
    for text in (line, f"{verb} {rest}"):
        if n := named(text):
            if n.verb == "type" and not n.text:
                return Rejected(text, "type needs text", index)
            if len(n.text) > MAX_TYPE_CHARS:
                return Rejected(text, f"type text longer than {MAX_TYPE_CHARS} chars", index)
            if (keys := _own_key(n)) and not clicked:
                return Command("press", {"keys": keys}, "press " + "+".join(keys), index)
            return Command("named", {"named": n}, text, index)
    if verb == "type" and _NEAR_MISS.match(rest):
        return Rejected(line, 'type in needs "Field" "text"', index)  # never typed word for word
    if verb == "type" and _half_quoted(rest):
        return Rejected(line, 'quote the whole text: type "text"', index)
    return None


def _half_quoted(rest: str) -> bool:
    """Quotes mixed into the words (`"hi" in "Subject"`, `in To "ana"`); one left open is for the text reader to refuse."""
    if rest[:1] == '"':
        return rest.count('"') > 1 and (rest[-1] != '"' or _TEXT_THEN_FIELD.match(rest) is not None)
    return rest[:1].isprintable() and rest[:1] not in "'#:" and '"' in rest  # a hidden first character is a pinned row: typed


def _bare(text: str) -> str:
    return (_COUNT.sub("", text) or text).strip().casefold().translate(_FOLD)


def _goes_on(rest: str, role: str) -> bool:
    """What follows a name that only begins another: it ends at a word ("Ana" is not "Anabel"), and a button
    may only go on with a count, dots or punctuation (a row or a field with any text)."""
    return (not rest or not rest[0].isalnum()) and (role in _ANY_TAIL or _TAIL.fullmatch(rest) is not None)


def fits(n: Named, table: ElementTable) -> list[int]:
    """The elements that answer to the name; type only a box that takes text, with no role word a field wins for focus, a button for a press."""
    if n.verb == "type":  # only a box that takes text; the guard still refuses a secret one
        return _fits(n, table, EDITABLE)
    if n.role is not None:
        return _fits(n, table, None)
    if n.verb != "press":
        return _fits(n, table, TEXT_ROLES) or _fits(n, table, None)
    hits = _fits(n, table, None)
    return [k for k in hits if table.elements[k].get("role") not in TEXT_ROLES] or hits


def _fits(n: Named, table: ElementTable, roles: frozenset[str] | None) -> list[int]:
    """The enabled elements that answer to the name: an equal one, else one that goes on as `_goes_on` allows.
    A real element wins over a word the Mac read off the screen (`read`); only a press may use those."""
    want = _bare(n.name)
    els = {k: el for k, el in table.elements.items()
           if (n.role is None or element_role(el) == n.role) and (roles is None or el.get("role") in roles)}

    def matches(read: bool) -> list[int]:
        own = {k: (_bare(element_name(el)), el) for k, el in els.items()
               if (el.get("read") is True) == read and (read and n.verb == "press" or not read and el.get("role") in ACTIONABLE)}
        # An equal name, even disabled, blocks the "starts with" fallback; a read word is a line, so only its whole name fits.
        cuts = {k: cut_text(element_name(el), PROMPT_VALUE_CHARS) for k, (_, el) in own.items()
                if len(element_name(el)) > PROMPT_VALUE_CHARS}
        # A long name equals what the list showed of it (`cut_text`): the same text is the same name, so a short name
        # that reads the same is a second answer. Claude may drop the `…`: that only counts when nothing else is equal.
        equal = [k for k, (s, _) in own.items() if s == want or (k in cuts and _bare(cuts[k]) == want)]
        return equal or [k for k, c in cuts.items() if _bare(c.removesuffix("…")) == want] or [
            k for k, (s, el) in own.items() if not read and s.startswith(want) and _goes_on(s[len(want):], el["role"])]

    return [k for k in matches(False) or matches(True) if els[k].get("enabled") is not False]


def _pick(n: Named, table: ElementTable) -> str | None:
    hits = fits(n, table)
    if len(hits) != 1:
        return None
    if n.verb == "type":
        return f"type #{hits[0]} {quote(n.text)}"
    return f"{n.verb} #{hits[0]}"


async def bind(n: Named, store: ElementStore, *, timeout_s: float = 2.0) -> str | None:
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout_s
    table = store.latest
    while True:
        if table is not None and (line := _pick(n, table)) is not None:
            return line
        left = end - loop.time()
        if left <= 0:
            return None
        try:
            async with asyncio.timeout(left):
                table = await store.next_table(table)
        except TimeoutError:
            return None
