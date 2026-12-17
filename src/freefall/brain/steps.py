"""Named lines made real, and finished steps made repeatable.

`bind_named` turns `press "Reply"` into `press #12` on the newest element list
once exactly one enabled element fits, so everything after it (the guard, the
client) judges the element the line really landed on, never the words written.
`repeatable` writes a step that ran as a line that finds its element again.
`Answers` catches an answer that only repeats the one before it on a screen that did not change.
"""
from __future__ import annotations

import asyncio
import re
from collections.abc import Callable

from ..commands import (
    ELEMENT_VERBS,
    MUTATING,
    Command,
    element_name,
    element_role,
    parse_line,
    quote,
)
from ..elements import ElementStore, ElementTable
from ..instant import SITES
from ..safety.gate import SAFE_COMBOS, SAFE_KEYS
from ..safety.offline import opens_bar
from . import names

FIELD_VERBS = {"el_focus", "el_press", "el_type", "click", "double"}  # steps that put the cursor somewhere
KEEP_FIELD = {"type", "scroll"}  # steps that leave the cursor where it was
MISSES = 3  # names in a row that are not on the screen: then the task ends
MAX_NAME = 40  # a longer name is a text (a mail title, a headline), not a control
_APP = re.compile(rf"[\w .&'+-]{{1,{MAX_NAME}}}")  # an app name: no address, no path
BIND_S = 2.0  # how long a named button may take to appear
FRESH_S = 0.3  # how long a line waits for a list read after the step before it
POLL_S = 0.02  # how often a wait for a name looks at the stop
ECHOES = (MUTATING - {"scroll"}) | {"named"}  # steps that, written twice on a screen that did not change, did nothing
AGAIN_KEYS = {"up", "down", "left", "right", "pageup", "pagedown", "tab", "delete", "forwarddelete"}  # meant to be pressed again
GEOMETRY = {"x", "y", "w", "h"}  # where an element is, not what it shows
NOTHING = "That did nothing: the screen is the same as before. Do something else, or say done."
STOPPED = "I tried that twice and nothing changed, so I stopped."


APP_SWITCH = ({"cmd", "tab"}, {"cmd", "space"}, {"cmd", "shift", "tab"}, {"control", "up"}, {"cmd", "shift", "5"})  # may bring another app forward


def keeps_app(before: Command | None) -> bool:
    """True when the step before could not change the front app or its menu: nothing, a scroll, or a safe key that is not an app switch."""
    if before is None or before.verb == "scroll":
        return True
    keys = set(before.args.get("keys") or ())
    return before.verb == "press" and not keys & {"space", "return"} and keys not in APP_SWITCH and (keys <= SAFE_KEYS or keys in SAFE_COMBOS)


def list_free(cmd: Command, before: Command | None) -> bool:
    """A scroll, an `open` or a plain key the guard never judges by the element list (not Return or Space) may run on the old list,
    unless the step before could change the app: the guard reads that app and its menu from the list, which is not here yet."""
    keys = set(cmd.args.get("keys") or ())
    if not keeps_app(before):
        return False
    return cmd.verb in ("scroll", "open") or (cmd.verb == "press" and not keys & {"space", "return"} and (keys <= SAFE_KEYS or keys in SAFE_COMBOS))


async def fresh(store: ElementStore, seen: int, stopped: Callable[[], bool]) -> None:
    """Return when a list (or a "still holds") has come since `seen` lists had come, FRESH_S at most."""
    loop = asyncio.get_running_loop()
    end = loop.time() + FRESH_S
    while store.received and store.received <= seen and not stopped() and loop.time() < end:
        await asyncio.sleep(POLL_S)


async def bind_named(cmd: Command, store: ElementStore, stopped: Callable[[], bool], seen: int = 0) -> Command | None:
    """The element command for a named line on the newest list, or None when no single enabled element
    fits within BIND_S, two fit on a list read after the last step (`seen` lists had come before it), or a stop
    comes first (looked at every POLL_S)."""
    loop = asyncio.get_running_loop()
    end = loop.time() + BIND_S
    line, n = None, cmd.args["named"]
    while line is None and not stopped() and loop.time() < end:
        line = await names.bind(n, store, timeout_s=POLL_S)
        if line is None and store.received > seen and store.latest is not None and len(names.fits(n, store.latest)) > 1:
            break
    table = store.latest  # the table `bind` chose: nothing awaited between its return and this read
    bound = parse_line(line, elements=table) if line is not None and table is not None else None
    if not isinstance(bound, Command):
        return None
    bound.source = cmd.raw
    return bound


def field_after(cmd: Command, field: Command | None, ok: bool, into: dict | None = None) -> Command | None:
    """The step that put the cursor where a plain `type` goes, once `cmd` has run (`ok`: it did not fail). cmd+t or cmd+l
    puts it in the address bar; one printable `type` keeps it there, with `into`, the field the client says it typed into."""
    if not ok:
        return None
    if opens_bar(cmd):
        return Command("press", {**cmd.args, "bar": True}, cmd.raw, cmd.index)
    if field is not None and "bar" in field.args and cmd.verb in KEEP_FIELD:
        once = cmd.verb == "type" and field.verb == "press" and cmd.args["text"].isprintable()
        return Command("type", {**cmd.args, "bar": True, "into": into}, cmd.raw, cmd.index) if once else None
    return cmd if cmd.verb in FIELD_VERBS else field if cmd.verb in KEEP_FIELD else None


def gone(cmd: Command) -> str:
    """The sentence he hears when name after name is not on the screen."""
    return f'I could not find "{cmd.args["named"].name}" on the screen, so I stopped.'


def missing(cmd: Command) -> str:
    """What Claude is told when a named line found no single element."""
    n = cmd.args["named"]
    return (f'{cmd.raw} did not run: no single enabled element is named "{n.name}" on the screen '
            "(missing, disabled or two of them). A press cannot use plain text under a link; press the link's own #N from the list, "
            "name something else, use a key, or say so.")


def repeatable(cmd: Command, *lists: ElementTable | None) -> str | None:
    """The line that does `cmd` again on another day, or None. Cannot: typed text, coordinates, elements without a
    name or named after what they hold (a row, a cell, a long text), an address that is not an everyday site, and
    a name that two elements of the list it ran on (one of `lists`) answer to even with its kind."""
    if cmd.verb in ELEMENT_VERBS - {"el_type"}:
        el = cmd.args["element"]
        name = element_name(el)
        if not name or len(name) > MAX_NAME or el.get("role") in {"AXRow", "AXCell"}:
            return None
        table = next((t for t in lists if t is not None and t.table == cmd.args.get("table")), None)
        return _named("focus" if cmd.verb == "el_focus" else "press", name, element_role(el), table, cmd.args["el"])
    if cmd.verb == "open":
        return cmd.raw if cmd.args["text"] in SITES.values() or _APP.fullmatch(cmd.args["text"]) else None
    return cmd.raw if cmd.verb == "press" else None


def _named(verb: str, name: str, role: str, table: ElementTable | None, n: int) -> str | None:
    """`press "Name"`; with the kind (`press checkbox "Name"`) when the name alone does not fit exactly element `n`
    (some other one, or none: a line that cannot bind is never saved); None when that still does not name `n`."""
    if table is None or names.fits(names.Named(verb, name), table) == [n]:
        return f"{verb} {quote(name)}"
    line = f"{verb} {role} {quote(name)}"
    kind = names.named(line)  # the form names.py reads, or not at all
    return line if kind == names.Named(verb, name, role) and names.fits(kind, table) == [n] else None


def looks_of(table: ElementTable | None) -> tuple | None:
    """What a list shows, without the numbers and places of its elements."""
    return None if table is None else tuple(tuple(sorted((k, v) for k, v in el.items() if k not in GEOMETRY)) for el in table.elements.values())


class Answers:
    """The answer before this one and the screen it was written for."""

    def __init__(self) -> None:
        self.lines: tuple[str, ...] | None = None  # its lines as written; None: it ran nothing, or cannot be told twice
        self.screen: tuple | None = None  # (what the list showed, the frame)
        self.echoes = 0  # answers in a row that only repeated the one before

    def queue(self, frame, table: ElementTable | None, live: bool) -> EchoQueue:
        """The dispatch queue for the answer written for this frame and list. The same screen is the same list and
        the same picture (a clock's pixels are a new picture); with no list there is no way to tell, so it never is.
        Not `live` (dry run: the screen never changes): a plain pass-through."""
        looks = looks_of(table)
        was, before = self.screen or (None, None)
        self.screen = (looks, frame)
        same = before is not None and table is not None and looks == was and (
            frame.seq == before.seq or frame.jpeg == before.jpeg)
        return EchoQueue(self, self.lines if same else None, live)


class EchoQueue(asyncio.Queue):
    """The lines of one answer on their way to the dispatcher. While the lines so far are the first lines of the
    answer before (on a screen that did not change) they are held; if the answer ends as that same answer they are
    dropped, else they go on at once."""

    def __init__(self, log: Answers, before: tuple[str, ...] | None, live: bool) -> None:
        super().__init__()
        self.log, self.before, self.ok = log, before, live
        self.lines: list[str] = []
        self.held: list[tuple] = []
        self.echo = self.over = False

    def _holding(self) -> bool:
        return self.ok and self.before is not None and tuple(self.lines) == self.before[:len(self.lines)]

    def _release(self) -> None:
        for item in self.held:
            super().put_nowait(item)
        self.held = []

    def put_nowait(self, item) -> None:
        if item is not None:
            self.lines.append(item[0].raw)
            self.ok = self.ok and item[0].verb in ECHOES and not AGAIN_KEYS.intersection(item[0].args.get("keys", ()))
            self.held.append(item)
            if not self._holding():
                self._release()
            return
        self.echo = self._holding() and len(self.lines) == len(self.before)
        for _, _, assessment, _ in self.held if self.echo else ():
            if assessment is not None:
                assessment.cancel()
        self.held = [] if self.echo else self.held
        self._release()
        super().put_nowait(None)

    def finish(self, ran: bool) -> str | None:
        """Once the answer has run (`ran`: a step did): remember it. The sentence to give when it only repeated the
        one before; `over` says the second time in a row, so it is for him and the task ends."""
        self.log.lines = tuple(self.lines) if self.ok and self.lines and (ran or self.echo) else None
        self.log.echoes = self.log.echoes + 1 if self.echo else 0
        self.over = self.log.echoes >= 2
        return (STOPPED if self.over else NOTHING) if self.echo else None
