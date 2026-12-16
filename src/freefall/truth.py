"""Done that did nothing: a request Freefall called done that changed nothing he can see.

The capture side says with every frame which boxes of it changed. Seen keeps only when and how much (never a
picture), so a step is judged from that, not from comparing pictures. A request is judged LATE_S after its last
step, because a page can load late; a capture that said nothing around a step, or does not say where, never makes an alarm.
"""
from __future__ import annotations

import re
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .commands import VERB_ALIASES
from .instant import FILLER

SENT = ("background", "drive")  # dry-run and guide send nothing, so nothing is expected to change
NEED = {"scroll": 0.02, "type": 0.0}  # share of the picture a step must change. A scroll moves a fifth of its window: the window is in no event, so a fifth of one tenth of the screen
OTHER = 0.0002  # a click's own change is a tick box (0.04%) or a star; only a blinking cursor (0.004%) is under this. Typing: any change at all
SHOWS = {"click", "double", "drag", "press"}  # the other verbs that change the screen. Not `open`: its window may be on another display or another app's
MENU_BAR = 0.03  # the top share of a whole-display frame
LATE_S, LOOK_S, ALIVE_S = 4.0, 1.0, 1.5  # a page may load this long after; a step needs this long to show; a capture that is up sends a frame this near a step
AGAIN_S, FIX_S, OVER_S = 30.0, 60.0, 5.0  # asked again; corrected; took over within
HIS_STOPS = ("Esc pressed twice", "Ctrl+C", "stopped")
TOOK_OVER = "user input"  # the reason of the interrupt a takeover makes (brain/loop.py USER)
KEY = re.compile(r"\S+\s+[^#\"\s]")  # `press` and a key, not a named or numbered element: save, copy, play in the background, Esc often show nothing
CORRECTED = re.compile(
    r"^(?:(?:ok|okay|no|nope|please|oh|hey)\b[\s,.!]*)*(?:the other one|not that one|that'?s not it|wrong (?:one|window|tab|page)"
    r"|eso no|ese no|el otro|no es eso|no es ese)[\s.!?]*$", re.IGNORECASE)
FILLERS = re.compile(rf"\b(?:{FILLER})\b|[^\w\s]", re.IGNORECASE)


def same_words(text: str) -> str:
    """The request without its fillers and marks, for 'the same thing again'."""
    return " ".join(FILLERS.sub(" ", text.lower()).split())


def shortcut_wrong(words: str, since: float, stopped: bool, same_screen: bool) -> bool:
    """He corrected or stopped the shortcut that ran `since` seconds ago, or asked for it again with the screen where it was."""
    fix = stopped or CORRECTED.match(words) is not None
    return (fix and since <= FIX_S) or (same_screen and since <= AGAIN_S)


def changes(f) -> list | None:
    """The `[x, y, w, h]` boxes a frame says changed, [] when none, None when it does not say."""
    rects = f.meta.get("changed_rects") or None  # [] beside a changed_rect is not "unchanged"
    if rects is None:
        rect = f.meta.get("changed_rect")
        rects = None if rect is None else [] if rect == [] else [rect]
    return rects if isinstance(rects, list) else None


def share(f) -> float:
    """How much of the picture changed, 0..1, leaving out the menu bar: 1 when it changed and the frame does not say where."""
    boxes = changes(f)
    if boxes is None:
        return 1.0 if f.changed else 0.0
    top = 0 if f.meta.get("region") else MENU_BAR * f.height  # a cropped capture of one app has no menu bar
    area = 0.0
    for box in boxes:
        if not (isinstance(box, list) and len(box) == 4 and all(type(v) is int for v in box)):
            return 1.0  # unreadable: assume it changed
        x, y, w, h = box
        area += max(0, min(x + w, f.width) - max(x, 0)) * max(0, y + h - max(y, top))
    return min(1.0, area / max(1, f.width * f.height))


class Seen:
    """When and how much of the picture changed, frame by frame, as the capture side said."""

    def __init__(self) -> None:
        self.log: deque[tuple[float, float]] = deque(maxlen=400)  # when, how much

    def moved(self, a: float, b: float, need: float) -> bool | None:
        """Did a frame after a, up to b, change at least `need` of the picture? None when no frame came near a: the capture was not up.
        A still screen sends no more once it has settled, and the capture keeps the old picture to compare with until it reports a
        change, so a late frame still carries every change since the step."""
        if not any(a - ALIVE_S < t <= a + ALIVE_S for t, _ in self.log):
            return None
        return any(s > 0 and s >= need for t, s in self.log if a < t <= b)


def verb_of(line: str) -> str:
    word = (line.split() or [""])[0]
    return VERB_ALIASES.get(word, word)


@dataclass
class Step:
    line: str
    t: float  # when it was sent
    sent: str  # how: the mode it ran in
    replied: bool | None  # a changed frame came within the app's wait; None = not known
    need: float | None  # the share of the picture it must change; None = a step whose effect cannot be seen, or that the app itself checked

    @property
    def verb(self) -> str:
        return verb_of(self.line)


@dataclass
class Req:
    t: float
    mode: str
    kind: str = ""  # the instant command, if it was one
    before: bytes | None = None
    steps: list[Step] = field(default_factory=list)
    stops: list[float] = field(default_factory=list)  # when he took over the mouse
    failed: bool = False
    end: float | None = None
    due: float = 0.0
    key: str = ""
    shown: dict[str, Any] = field(default_factory=dict)  # asked, steps, no_shot, took: what an entry carries, cleaned when the request ended

    @property
    def seen(self) -> list[Step]:
        return [s for s in self.steps if s.need is not None]

    def did(self) -> str:
        return ", ".join(s.verb for s in self.steps if s.verb not in ("done", "say", "inspect")) or self.kind


class Truth:
    """One session's requests, judged by what the capture saw. `note(kind, why, req, asked=)` writes an entry."""

    def __init__(self, note: Callable[..., None]) -> None:
        self.note, self.seen = note, Seen()
        self.cur: Req | None = None
        self.last: Req | None = None
        self.pending: list[Req] = []
        self.now = 0.0  # the newest time any of it told

    # --- what the session tells
    def frame(self, f) -> None:
        self.seen.log.append((f.t, share(f)))
        self.now = max(self.now, f.t)
        for r in [r for r in self.pending if f.t >= r.due]:
            self._judge(r, f.t)

    def begin(self, t: float, mode: str, kind: str, before: bytes | None) -> None:
        self.now = max(self.now, t)
        for r in list(self.pending):
            self._judge(r, t)  # he moved on: judged with what was seen
        self.last = self.cur if self.cur and self.cur.end is not None else self.last
        self.cur = r = Req(t, mode, kind, before)
        if kind:
            r.end = t
        if kind in ("scroll", "repeat") and mode in SENT:  # no words, so the same scroll again is the repeat
            r.key = "scroll"
            if self.last and self.last.key == "scroll":
                self._again(t)

    def failed(self) -> None:
        if self.cur:
            self.cur.failed = True

    def over(self, t: float) -> None:
        if self.cur:
            self.cur.stops.append(t)

    def step(self, rec: dict[str, Any]) -> None:
        extra, line = rec.get("extra") or {}, str(rec.get("command") or "")
        if self.cur is None or rec.get("dispatched_t") is None:
            return
        verb, cur = verb_of(line), self.cur
        shows = (verb in NEED or verb in SHOWS) and not (verb == "press" and KEY.match(line))
        ran = extra.get("verdict") != "deny" and not extra.get("error")
        checked = extra.get("moved") in ("yes", "no")  # the app looked at the page itself, and said so (at the end of the page it also says "Already at the bottom")
        need = NEED.get(verb, OTHER) if shows and ran and not checked else None
        answered = rec.get("app_response_t") is not None or (None if cur.kind else False)  # a local run is logged before the capture answers
        cur.steps.append(Step(line, rec["dispatched_t"], cur.mode, answered, need))
        if cur.kind and cur.mode in SENT and cur.seen and cur not in self.pending:  # a local run has no run_done: its first step starts its wait
            cur.due = rec["dispatched_t"] + LATE_S
            self.pending.append(cur)

    def said(self, words: str, t: float) -> None:
        """His words, the first of a request: the same again, or a correction of the request before."""
        last = self.last
        if last is None or last.end is None or not words:
            return
        if last.key and last.key == same_words(words):
            self._again(t)
        elif last.did() and t - last.end <= FIX_S and CORRECTED.match(words):
            self.note("he_corrected", f'he said "{words}" after: {last.did()}', last, asked=last.shown.get("asked", ""))

    def finish(self, rec: dict[str, Any], shown: dict[str, Any]) -> None:
        r = self.cur
        if r is None or r.kind:
            return
        self.now = max(self.now, rec["t"])
        r.end, r.shown, r.key = rec["t"], shown, same_words(shown["asked"])
        r.due = max(r.end, max((s.t for s in r.seen), default=0.0) + LATE_S)
        status = rec.get("status")
        his = status == "stopped" and str(rec.get("summary") or rec.get("error")) in HIS_STOPS
        self._over(r, r.stops + ([r.end] if his else []))
        if status == "done" and r.mode in SENT and r.seen:
            self.pending.append(r)

    # --- what it decides
    def _unchanged(self, r: Req, upto: float) -> bool | None:
        seen = r.seen
        moved = self.seen.moved(seen[0].t, upto, min(s.need for s in seen)) if seen else None
        return None if moved is None else not moved

    def _judge(self, r: Req, upto: float) -> None:
        self.pending.remove(r)
        if not r.failed and self._unchanged(r, upto):
            self.note("nothing_changed", f"said done, but the screen did not change after: {r.did()}", r)

    def _again(self, t: float) -> None:
        last = self.last
        if last and last.end is not None and t - last.end <= AGAIN_S and not last.failed and self._unchanged(last, t):
            self.note("asked_again", f"asked again {t - last.end:.0f} s after it was called done", last)

    def _over(self, r: Req, stops: list[float]) -> None:
        for s in r.seen:
            hit = [t for t in stops if s.t + LOOK_S <= t <= s.t + OVER_S]
            if hit and self.seen.moved(s.t, hit[0], s.need) is False:
                self.note("he_took_over", f"he took over {hit[0] - s.t:.0f} s after a step that did nothing: {s.verb}", r)
                return
