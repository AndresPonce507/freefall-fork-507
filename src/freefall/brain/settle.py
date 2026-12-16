"""When the screen has settled after an action, and whether the planner needs a picture.

A step is settled at the first of: a changed frame followed by QUIET_S without
a newer changed one; an unchanged frame (`changed_rect: []`) taken at least
`unchanged_after` after the action; the caller's timeout. The client sends
`changed_rect` in a separate event just after its frame, so a frame without it
is a change only when its bytes differ and is never known to be unchanged.
"""
from __future__ import annotations

import asyncio
import re
from collections.abc import Callable, Sequence

from ..commands import Command
from ..elements import ACTIONABLE, ElementStore, ElementTable, element_name, useful
from ..textfold import fold
from ..types import Frame

QUIET_S = 0.12
UNCHANGED_AFTER_S = 0.2
OPEN_UNCHANGED_AFTER_S = 0.6  # an app takes longer than a click to show itself
POLL_S = 0.015
LIMIT_S = 4.0  # the longest a page's list is waited for before Claude is asked
LOOK_S = 0.2  # how often the list is looked at while waiting
ENOUGH = 30  # a list this long needs no more waiting
QUIET_APPS = frozenset({"terminal", "iterm2", "iterm", "ghostty", "kitty", "alacritty", "warp", "wezterm", "hyper"})  # list nothing, whatever loads
GOOD_LIST = 8  # named, enabled, actionable elements that make the picture unnecessary
SPREAD = 0.4  # ...and they must reach down this share of the frame: a browser's toolbar alone is not the screen


def pauses(cmd: Command) -> bool:
    """True when the next line of the same answer should wait for the screen."""
    if cmd.verb in {"open", "click", "double", "el_press"}:
        return True
    keys = cmd.args.get("keys") or []
    if cmd.verb == "type":
        return str(cmd.args.get("text", "")).endswith("\n")  # a line break submits like Return
    return cmd.verb == "press" and bool(keys) and (keys[-1] == "return" or "cmd" in keys)


def _change(f: Frame) -> bool | None:
    """True changed, False known unchanged, None not known yet."""
    rect = f.meta.get("changed_rect")
    if rect == []:
        return False
    return True if rect or f.changed else None


def is_settled(frames: Sequence[Frame], since: float, now: float, *, unchanged_after: float = UNCHANGED_AFTER_S) -> bool:
    last = same = None
    for f in frames:
        if f.t <= since:
            continue
        changed = _change(f)
        if changed:
            last = f.t
        elif changed is False:
            same = f.t
    if last is not None and now - last >= QUIET_S:
        return True
    return same is not None and same >= since + unchanged_after and (last is None or same > last)


async def wait(ring, now: Callable[[], float], since: float, after: Command | None, timeout: float,
               stopped: Callable[[], bool]) -> None:
    """Return when the screen has settled after the action that ended at `since`; at once on a stop."""
    gap = OPEN_UNCHANGED_AFTER_S if after is not None and after.verb == "open" else UNCHANGED_AFTER_S
    end = now() + timeout
    while not stopped() and now() < end and not is_settled(ring.latest(16), since, now(), unchanged_after=gap):
        await asyncio.sleep(POLL_S)


def loads(step: Command | None, listed: int) -> bool:
    """True when `step` may have loaded a page or switched app and `listed` useful elements are too few to work with.

    A list with something in it is waited on only after `open` or a key with cmd (cmd+t, cmd+r): a click or Return in a small window is not a page."""
    if step is None or not pauses(step) or listed >= GOOD_LIST:
        return False
    return listed == 0 or step.verb == "open" or "cmd" in (step.args.get("keys") or [])


async def look_until_filled(store: ElementStore, key: str, stopped: Callable[[], bool]) -> None:
    """Look at the newest list every LOOK_S until it has settled (the same count twice in a row, or ENOUGH),
    LIMIT_S at most, and at once on a stop. An app that still lists nothing at the limit is remembered in `store.dry`."""
    loop = asyncio.get_running_loop()
    end, before = loop.time() + LIMIT_S, None
    while not stopped():
        got = useful(store.latest)
        if got >= ENOUGH or (got and got == before):
            return
        if loop.time() >= end:
            if not got:
                store.dry.add(key)
            return
        before, look = got, loop.time() + LOOK_S
        while not stopped() and loop.time() < min(look, end):
            await asyncio.sleep(POLL_S)


class Page:
    """Before a model call, a list that is empty after a step that loads a page is waited for, not asked about empty."""

    def __init__(self) -> None:
        self.ran = 0  # steps that had run when the model was last asked

    async def ready(self, store: ElementStore | None, ran: int, step: Command | None, app: str | None, stopped: Callable[[], bool]) -> None:
        """Wait for the page's list when it is needed; a stop ends it at once and the run loop sees the stop.

        Not waited for: a first turn, a list that is good, an app that listed nothing through a whole wait before."""
        fresh, self.ran = ran > self.ran, ran
        if store is None:
            return
        key, got = app or "", useful(store.latest) if store.received else GOOD_LIST
        if got:
            store.dry.discard(key)
        if fresh and key not in store.dry and key.casefold() not in QUIET_APPS and loads(step, got):
            await look_until_filled(store, key, stopped)


def small_change(f: Frame, base: Frame | None, min_area: float) -> bool:
    """True when the client says only a small region changed ([] = none).

    Never small when, compared with `base`, a window appeared or closed
    (the client's window count) or the captured area changed size: a
    dialog or sheet matters however few pixels it covers."""
    if base is not None and (
        f.meta.get("windows") != base.meta.get("windows") or (f.width, f.height) != (base.width, base.height)
    ):
        return False
    rect = f.meta.get("changed_rect")
    if not isinstance(rect, list):
        return False
    if not rect:
        return True
    if len(rect) != 4:
        return False
    return rect[2] * rect[3] < min_area * f.width * f.height


# A request for words on the screen: a read-out or a question about them. Matched on the
# request lowercased and without accents, English and Spanish. "mark it as read" is a command.
_READ_OUT = re.compile(
    r"(?<!\bas )(?<!\bmark )(?<!\bit )(?<!\ball )\bread\b"
    r"|\bsummar(?:y|i[sz]\w*)|\bsum up\b|\btl;?dr\b|\btranslat\w*|\bgist\b|\bexplain\b|\bexplica\w*"
    r"|\bwhat\b[^?.!]*\bsays?\b|\btell me what\b|\bwhat(?:'s| is)? (?:in|on) (?:this|that|the|it)\b"
    r"|\blee(?:me|lo|la|los|las|selo|sela)\b|\blee (?:esto|eso|este|ese|el|la|los|las)\b"
    r"|\bque (?:me |te |le |nos |les )?(?:dijo|dice|dijeron|escribio|escribe|pone|mando|manda)\b"
    r"|\bresum(?:en|ir|elo|ela|eme)\b|\bresume (?:esto|eso|este|ese)\b|\btraduc\w*"
)
# A question, with or without its question mark, is asked about what is on the screen.
_QUESTION = re.compile(
    r"^(?:what|who|whose|when|where|which|why|how|is|are|was|were|do|did|does|any|anything"
    r"|que|quien|quienes|como|cuando|cuanto|cuanta|cuantos|cuantas|donde|cual|cuales|por que|de que|hay)\b|\?$"
)
# "can you open Mail?" is a command in a question's clothes.
_ASKED_COMMAND = re.compile(
    r"^(?:(?:can|could|would|will) you |please |pls |por favor |(?:me )?(?:puedes|podrias|puede|podria) )*"
    r"(?:open|click|press|type|send|close|scroll|go|mark|reply|search|select|drag|quit|launch|play|pause"
    r"|abr\w*|cierr\w*|cerr\w*|escrib\w*|env\w*|mand\w*|busc\w*|pulsa\w*|presion\w*|selecciona\w*)\b"
)


def asks_to_read(task: str) -> bool:
    """True when the request needs the words on screen: send the picture and the full text."""
    text = fold(task.lower().replace("\u2019", "'")).encode("ascii", "ignore").decode().strip(" \t.!")
    return _READ_OUT.search(text) is not None or (_QUESTION.search(text) is not None and not _ASKED_COMMAND.match(text))


def wants_image(table: ElementTable | None, frame: Frame, *, guide: bool, look: bool) -> bool:
    """A screenshot goes out unless nobody asked to look and the element list is this frame's whole screen.

    That means a table read for this frame or a later one, with GOOD_LIST usable elements
    spread over SPREAD of the frame (the list has no window of its own to measure against)."""
    if guide or look or table is None or table.frame_seq < frame.seq:
        return True
    ys = [el["y"] + el["h"] // 2 for el in table.elements.values()
          if element_name(el) and el.get("enabled") is not False and el["role"] in ACTIONABLE]
    return len(ys) < GOOD_LIST or max(ys) - min(ys) < SPREAD * table.height
