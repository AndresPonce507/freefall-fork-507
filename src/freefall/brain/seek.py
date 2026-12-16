"""`find "text"` and `wait for "text" [seconds]`: the app looks for a name on the element list itself.

`find` scrolls the list under the pointer and looks after each scroll; `wait for` only looks.
Neither calls the model in between, neither can click, type or press, and a stop ends either at once.
"""
from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable

from ..clock import ActionTiming
from ..commands import MAX_POINT_CHARS, Command, Parsed, Rejected, _unquote, quote
from ..elements import ElementStore, ElementTable

FIND_S = 8.0  # how long a find may scroll
MAX_WAIT_S = 60  # the default and the most a wait may last
STEP_S = 0.6  # no new list this long after a scroll: scroll again
IDLE_SCROLLS = 3  # scrolls that bring no new list: the list has ended, the name is not on it
POLL_S = 0.02  # how often a look checks the list and the stop
SCROLL_PX = 300  # less than a page, so no row is skipped
VERBS = {"find", "wait_for"}
_FOR = re.compile(r"for\s+", re.IGNORECASE)
_ARGS = re.compile(r'("(?:[^"\\]|\\.)+")(?:\s+(\d+)\s*s?)?')
_USAGE = {"find": 'find needs a quoted name: find "text"',
          "wait": 'wait for needs a quoted name and optional seconds: wait for "text" 30'}


def parse(verb: str, rest: str, raw: str, index: int) -> Parsed | None:
    """`find "text"` or `wait for "text" [seconds]` as a Command; None for any other line (prose, `wait MS`)."""
    waiting = verb == "wait"
    if waiting and not (lead := _FOR.match(rest)):
        return None
    m = _ARGS.fullmatch(rest[lead.end():] if waiting else rest)
    if m is None or (m[2] and not waiting):
        return None if raw[:1].isupper() and not waiting else Rejected(raw, _USAGE[verb], index)
    text = _unquote(m[1])
    if not (text.strip() and len(text) <= MAX_POINT_CHARS and text.isprintable()):
        return Rejected(raw, f"{verb} needs 1-{MAX_POINT_CHARS} printable characters", index)
    if not waiting:
        return Command("find", {"text": text}, raw, index)
    if m[2] and int(m[2]) == 0:
        return Rejected(raw, "wait for needs at least 1 second", index)
    return Command("wait_for", {"text": text, "seconds": min(int(m[2] or MAX_WAIT_S), MAX_WAIT_S)}, raw, index)


def shows(table: ElementTable, text: str) -> bool:
    """True when any element's name or value holds `text` (case ignored)."""
    want = text.casefold()
    return any(want in str(el.get(k, "")).casefold() for el in table.elements.values() for k in _shown_keys(el))


def _shown_keys(el: dict) -> tuple[str, ...]:
    """The keys that show on screen; the single-line field Claude just typed into shows its own text, which is not a match."""
    if el.get("focused") and el["role"] in {"AXTextField", "AXSearchField", "AXComboBox"}:
        return ("title", "label", "placeholder")
    return ("title", "label", "placeholder", "value")


async def look(store: ElementStore, text: str, *, end: float, stopped: Callable[[], bool],
               scroll: Callable[[], Awaitable[None]] | None = None) -> bool:
    """True when `text` shows on a list before loop time `end`; False when time ran out or a stop came first.
    With `scroll`, each new list that does not show it is scrolled once more."""
    loop = asyncio.get_running_loop()
    seen, scroll_at, idle = None, 0.0, 0
    while not stopped() and (now := loop.time()) < end:
        table = store.latest
        if table is not None and table is not seen:
            seen, scroll_at, idle = table, now, 0
            if shows(table, text):
                return True
        if scroll is not None and now >= scroll_at:
            if idle == IDLE_SCROLLS:
                return False
            await scroll()
            idle += 1
            scroll_at = loop.time() + STEP_S
        await asyncio.sleep(POLL_S)
    return False


class Seeking:
    """Mixed into `Brain`, which owns the state used here."""

    async def _scroll_page(self, frame) -> None:
        frame = self.ring.newest() or frame  # the client refuses a scroll aimed at an older screen (stale_target)
        x, y = self._cursor_px(frame) or (frame.width // 2, frame.height // 2)
        cmd = Command("scroll", {"x": x, "y": y, "dx": 0, "dy": SCROLL_PX}, f"scroll {x} {y} 0 {SCROLL_PX}")
        now = self.clock.now()
        await self._dispatch(cmd, ActionTiming(0, 0, cmd.raw, now, now, now, now, now), frame)

    async def _seek(self, cmd: Command, frame, timing: ActionTiming) -> None:
        text, finding = cmd.args["text"], cmd.verb == "find"
        budget = FIND_S if finding else cmd.args["seconds"]
        scroll = (lambda: self._scroll_page(frame)) if finding else None
        end = asyncio.get_running_loop().time() + budget
        found = self.elements is not None and await look(self.elements, text, end=end, stopped=self._stopping, scroll=scroll)
        self._repeatable = False  # a replay could not scroll to it or wait for it
        timing.dispatched_t = self.clock.now()
        if found:
            self.confirmed.append(f"{cmd.raw} (found)")
        elif self._stopping():
            self.confirmed.append(f"{cmd.raw} (skipped: interrupted)")
        else:
            self._missing = True  # what follows names it: the rest of the turn is skipped
            self.confirmed.append(f"{cmd.raw} (not found)")
            self.feedback.append(
                f"{cmd.raw} did not find it: nothing on the screen shows {quote(text)} after {budget:g} s of scrolling. "
                "Use the app's search, another word, or say so."
                if finding else
                f"{cmd.raw} gave up: {quote(text)} did not show within {budget:g} s. Say so or try another way."
            )
            self.print(f"  NOT FOUND {cmd.raw}")
        self._finish_timing(timing)
