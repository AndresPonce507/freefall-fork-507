"""Accessibility element tables from the client (`ax.elements`, PROTOCOL.md).

The client reads the target app's accessibility tree into a numbered table
(id, role, name, value, enabled, rect in the frame's pixels) and pushes it
when it changes. The planner gets it next to the screenshot and may act on an
element by id (`press #12`, `type #7 "Jev"`, `focus #3`) instead of guessing
pixels. The client re-reads the element before acting and refuses with
`stale_target` when its role, name or frame changed since the table.

Privacy: tables are accepted only from a client that limits capture and input
to one target app; the client reads only that app's process. Elements whose
centre is outside the frame are dropped here as well, so nothing the
screenshot does not show reaches a model through the table.
"""
from __future__ import annotations

import asyncio
import math
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from .commands import element_name, element_role, quote
from .textfold import seen

MAX_ELEMENTS = 150  # what the prompt may carry; the client sends at most this many
MAX_WIRE_ELEMENTS = 300  # a table longer than this is refused outright
MAX_TEXT = 400  # one text value from the client; a read-out may need a whole email
PROMPT_VALUE_CHARS = 60
READ_VALUE_CHARS = 400  # per text when the request is a read-out
READ_TOTAL_CHARS = 6000  # all the text in one read-out list
TEXT_KEYS = ("title", "label", "placeholder", "id", "value")
ACTIONABLE = {
    "AXButton", "AXCheckBox", "AXRadioButton", "AXMenuItem", "AXMenuButton", "AXPopUpButton", "AXLink",
    "AXDisclosureTriangle", "AXTab", "AXTextField", "AXTextArea", "AXSearchField", "AXComboBox", "AXCell", "AXRow",
    "AXSlider", "AXIncrementor", "AXColorWell",
}
TEXT_ROLES = frozenset({"AXTextField", "AXTextArea", "AXSearchField", "AXComboBox"})
EDITABLE = TEXT_ROLES | {"AXSecureTextField"}
MENU_ROLES = frozenset({"AXMenuItem", "AXMenuBarItem", "AXMenuButton"})
WINDOW_BUTTON = re.compile(r"(?:close|minimi[sz]e|zoom|full[ -]?screen|cerrar|minimizar|ampliar|pantalla completa)(?: button| botón)?")
WHY_COUNTS = ("windows", "roots", "read", "off_display", "covered", "unnamed")  # what the client counts when it lists nothing


def _clean_text(v: Any) -> str | None:
    """One line of printable text, capped; None when empty or not a string."""
    if not isinstance(v, str):
        return None
    s = " ".join(seen(v).split())
    return s[:MAX_TEXT] or None


def cut_text(s: str, n: int) -> str:
    """`s` cut to `n` characters; a cut one loses its end spaces and ends in `…`, so a reader can tell it was cut."""
    return s if len(s) <= n else s[:n].rstrip() + "…"


def _shown(sep: str, part: str) -> str:
    """` "text"` after `sep`, or nothing when the budget left no text."""
    return f"{sep}{quote(part)}" if part else ""


def _int(v: Any) -> int | None:
    return v if type(v) is int and -(2**31) <= v < 2**31 else None


def _spend(items: list[tuple[int, dict]], cap: int, room: float, wide: set[int] = frozenset()) -> tuple[dict[int, tuple[str, str]], int]:
    """Each element's name and value cut to `cap` (`cut_text`), from a budget of `room` spent on the longest first;
    the value of an element in `wide` may run to READ_VALUE_CHARS.

    Returns the texts by element and how many got no room."""
    shown: dict[int, tuple[str, str]] = {}
    left = 0

    def take(s: str | None, cap: int = cap) -> str:
        nonlocal room, left
        if not s:
            return ""
        n = int(min(cap, room))
        room -= min(n, len(s))
        left += n == 0
        return cut_text(s, n) if n else ""

    def size(item: tuple[int, dict]) -> int:
        return len(element_name(item[1]) or "") + len(item[1].get("value") or "")

    for n, el in sorted(items, key=lambda item: -size(item)):
        name, value = element_name(el), el.get("value")
        shown[n] = (take(name), take(value, max(cap, READ_VALUE_CHARS) if n in wide else cap) if value != name else "")
    return shown, left


def _twins(items: list[tuple[int, dict]], shown: dict[int, tuple[str, str]]) -> set[int]:
    """The elements whose role and shown name another one has as well: `press "Add to cart"` would fit them all."""
    seen = Counter((element_role(el), shown[n][0]) for n, el in items if shown[n][0])
    return {n for n, el in items if shown[n][0] and seen[(element_role(el), shown[n][0])] > 1}


def _under(items: list[tuple[int, dict]], pointer: tuple[int, int]) -> int | None:
    """The smallest element that covers the point (the earlier one on a tie), or None."""
    px, py = pointer
    hits = [(el["w"] * el["h"], n) for n, el in items if el["x"] <= px < el["x"] + el["w"] and el["y"] <= py < el["y"] + el["h"]]
    return min(hits)[1] if hits else None


@dataclass
class ElementTable:
    table: str  # the client's id for this table; element commands carry it back
    frame_seq: int
    width: int  # the frame size the rects are in
    height: int
    elements: dict[int, dict]
    truncated: bool = False
    title: str = ""  # the front window's title, which the client sends with the list
    nothing: str = ""  # counts the client sends with an empty list, saying where the page went missing
    t: float = field(default_factory=time.monotonic)

    def get(self, n: int) -> dict | None:
        return self.elements.get(n)

    def __len__(self) -> int:
        return len(self.elements)

    def fits(self, width: int, height: int) -> bool:
        return (self.width, self.height) == (width, height)

    def lines(self, space: str = "pixels", limit: int = MAX_ELEMENTS, read: bool = False, bare: bool = False,
              pointer: tuple[int, int] | None = None) -> list[str]:
        """Compact prompt lines: `#2 button "Search" @734,144`.

        The point is the element's centre in the coordinate space the model
        writes (pixels or the 0-1000 grid), so it can match ids to the image.
        `read` (a read-out request) carries each text up to READ_VALUE_CHARS,
        READ_TOTAL_CHARS in all, the longest texts first, and a last line counting
        the texts left out; otherwise each text is cut to PROMPT_VALUE_CHARS.
        A cut text ends in `…`.
        `bare` leaves out the `#N` and the `@x,y`: `button "Search"`, for a turn whose answer names things, never numbers them;
        only a line whose role and name another line repeats keeps its `#N`, the one way to tell twins apart.
        The focused text field carries up to READ_VALUE_CHARS of its text, so the draft he asks to change reaches Claude whole.
        `pointer` (x, y in the frame's pixels) tags the smallest element under it "(under the pointer)".
        """
        items = list(self.elements.items())[:limit]
        cap, room = (READ_VALUE_CHARS, READ_TOTAL_CHARS) if read else (PROMPT_VALUE_CHARS, math.inf)
        focused = {n for n, el in items if el.get("focused") and el.get("role") in TEXT_ROLES}
        shown, left = _spend(items, cap, room, focused)
        twins = _twins(items, shown) if bare else set()
        under = _under(items, pointer) if pointer else None
        out = []
        for n, el in items:
            name, value = shown[n]
            line = ("" if bare and n not in twins else f"#{n} ") + element_role(el) + _shown(" ", name) + _shown(" = ", value)
            tags = (" (focused)" if el.get("focused") else "") + (" (under the pointer)" if n == under else "")
            if el.get("enabled") is False:
                line += " (disabled)"
            out.append(line + tags if bare else f"{line} @{self._centre(el, space)}{tags}")  # after the @: the run record's field cut needs it next
        return out + ([f"(texts left out, no room: {left})"] if left else [])

    def twins_only(self) -> ElementTable:
        """The table with only the elements a bare list numbers: what an answer on a bare turn may press by `#N`."""
        items = list(self.elements.items())
        keep = _twins(items, _spend(items, PROMPT_VALUE_CHARS, math.inf)[0])
        return ElementTable(self.table, self.frame_seq, self.width, self.height, {n: self.elements[n] for n in keep})

    def _centre(self, el: dict, space: str) -> str:
        cx, cy = el["x"] + el["w"] // 2, el["y"] + el["h"] // 2
        if space == "norm1000":
            cx, cy = round(cx * 1000 / max(1, self.width)), round(cy * 1000 / max(1, self.height))
        return f"{cx},{cy}"

    def state_text(self, limit: int = 40) -> str:
        """Names and values for a decision question ("App state ...")."""
        parts = []
        for n, el in list(self.elements.items())[:limit]:
            name, value = element_name(el), el.get("value")
            if not (name or value):
                continue
            s = f"{element_role(el)} {quote(name[:40])}" if name else element_role(el)
            if value and value != name:
                s += f" = {quote(value[:PROMPT_VALUE_CHARS])}"
            parts.append(s)
        return "; ".join(parts)


def _nothing(v: Any) -> str:
    """The client's counts for an empty list as one line; "" unless every one is a plain number (no text gets through)."""
    if not isinstance(v, dict):
        return ""
    counts, secs = [v.get(k) for k in WHY_COUNTS], v.get("seconds")
    if not all(type(c) is int and 0 <= c < 10**6 for c in counts) or type(secs) not in (int, float) or not 0 <= secs < 3600:
        return ""
    return " ".join(f"{k}={c}" for k, c in zip(WHY_COUNTS, counts)) + f" seconds={secs:.2f}"


def useful(t: ElementTable | None) -> int:
    """How many elements of a list say something about the page: not the menu bar's, not a window's own buttons."""
    return 0 if t is None else sum(
        1 for e in t.elements.values() if e["role"] not in MENU_ROLES and not WINDOW_BUTTON.fullmatch((element_name(e) or "").lower()))


def _add_element(out: dict[int, dict], e: Any, w: int, h: int) -> None:
    """Check one element of the payload; add it to `out` when its centre is on the w x h frame."""
    if not isinstance(e, dict):
        raise ValueError("invalid element")
    n, role = _int(e.get("n")), _clean_text(e.get("role"))
    box = [_int(e.get(k)) for k in ("x", "y", "w", "h")]
    if n is None or n < 1 or role is None or None in box or n in out:
        raise ValueError("invalid element")
    x, y, ew, eh = box
    if ew <= 0 or eh <= 0 or not (0 <= x + ew // 2 < w and 0 <= y + eh // 2 < h):
        return  # not on the frame: the model cannot see it, so it does not get it
    el: dict[str, Any] = {"role": role[:64], "x": x, "y": y, "w": ew, "h": eh}
    for k in TEXT_KEYS:
        v = _clean_text(e.get(k))
        if v:
            el[k] = v
    if e.get("enabled") is False:
        el["enabled"] = False
    if e.get("focused") is True:
        el["focused"] = True
    if e.get("read") is True:  # read off the screen by the client, not told by the app
        el["read"] = True
    out[n] = el


def parse_table(data: dict) -> ElementTable:
    """Validate an `ax.elements` payload. Raises ValueError when malformed.

    Keeps elements whose centre lies inside the frame and caps the table at
    MAX_ELEMENTS in the client's order (actionable and enabled first).
    """
    table, seq, frame, els = data.get("table"), data.get("frame_seq"), data.get("frame"), data.get("elements")
    if not (isinstance(table, str) and 0 < len(table) <= 64 and table.isprintable()):
        raise ValueError("invalid element table id")
    if _int(seq) is None or seq < 0:
        raise ValueError("invalid element table frame_seq")
    if not (isinstance(frame, list) and len(frame) == 2 and all(_int(v) is not None and v > 0 for v in frame)):
        raise ValueError("invalid element table frame size")
    if not isinstance(els, list) or len(els) > MAX_WIRE_ELEMENTS:
        raise ValueError("invalid or oversized element list")
    w, h = frame
    out: dict[int, dict] = {}
    for e in els:
        _add_element(out, e, w, h)
        if len(out) >= MAX_ELEMENTS:
            break
    capped = len(out) >= MAX_ELEMENTS and len(els) > len(out)
    title = data.get("title") if isinstance(data.get("title"), str) else ""
    return ElementTable(table, seq, w, h, out, truncated=data.get("truncated") is True or capped, title=title[:200],
                        nothing=_nothing(data.get("nothing_listed")))


class ElementStore:
    """The newest table from the client, and a way to wait for one that
    matches a frame (the client reads AX right after it sends the frame)."""

    def __init__(self) -> None:
        self.latest: ElementTable | None = None
        self._changed = asyncio.Event()  # frame updates, including unchanged tables
        self._replaced = asyncio.Event()  # Live lookups wait for new contents only
        self.received = 0
        self.dry: set[str] = set()  # apps whose list stayed empty through a whole page wait: not waited for again

    def put(self, table: ElementTable) -> None:
        self.latest = table
        self.received += 1
        self._changed.set()
        self._replaced.set()

    def receive(self, data: dict) -> None:
        """An `ax.elements` payload: a full table, or `unchanged: true` saying
        the table it names still holds for a newer frame."""
        if data.get("unchanged") is True:
            t, seq, frame = self.latest, data.get("frame_seq"), data.get("frame")
            if t is not None and data.get("table") == t.table and _int(seq) is not None and frame == [t.width, t.height]:
                t.frame_seq = max(t.frame_seq, seq)
                self.received += 1
                self._changed.set()
            return
        self.put(parse_table(data))

    def clear(self) -> None:
        self.latest = None

    def for_frame(self, width: int, height: int) -> ElementTable | None:
        t = self.latest
        return t if t is not None and t.fits(width, height) else None

    async def next_table(self, previous: ElementTable | None) -> ElementTable:
        """Wait for new contents. An `unchanged` update only advances frame_seq."""
        while self.latest is None or self.latest is previous:
            self._replaced.clear()
            await self._replaced.wait()
        return self.latest

    async def wait_for(self, seq: int, width: int, height: int, timeout: float = 0.3) -> ElementTable | None:
        """The newest table for this frame size, waiting (bounded) for one
        read at or after frame `seq` when the newest is older."""
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        while True:
            t = self.latest
            if t is not None and t.frame_seq >= seq:
                break
            left = end - loop.time()
            if left <= 0 or self.received == 0:
                break
            self._changed.clear()
            try:
                await asyncio.wait_for(self._changed.wait(), left)
            except TimeoutError:
                break
        return self.for_frame(width, height)
