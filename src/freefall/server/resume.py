"""A touch of the Mac pauses a task instead of ending it; "continue" and "try again" do what he means.

`session.resume` knows the planned task that is running, the one that was cut short (with the steps that
already ran) and the last thing he asked for. A bump (mouse movement alone, a second at most) is a pause that
goes on by itself once he has been still for IDLE_S, in the same app, with a fresh look at the screen. Anything
else (a click, a key, a scroll, a drag, long movement) is him taking over: the task waits for "continue".
Time comes in through `now` and `sleep`, so tests never wait.
"""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass

from .. import instant
from ..providers.base import ProviderError

IDLE_S = 1.5  # still this long and the task goes on
GIVE_UP_S = 20.0  # bumps this long and the task ends
TALK_S = 4.0  # he is talking: his words are judged before the pause goes on, at most this long after the last one
FRESH_S = 600.0  # "continue" takes up a task that ended less than this long ago
POLL_S = 0.1
LOOK_AFTER_S = 0.1  # the screen as it was this long after his last touch is fresh enough to go on from
PAUSED = "Paused while you use the Mac"
BACK = "He used the Mac himself for a moment; look again before the next step."
MAYBE = " The step {} was cut off when he took over: check the screen, it may have happened."
REPLACED = "The step {} was cut off when he asked for something new: check the screen, it may have happened."
GO_ON = "He asked you to go on with this task; the steps already done are listed, do not repeat them."
WAITS = "Paused. Say continue to go on."  # also the label: the Mac shows at most 40 characters
NOTHING = {"go on": "There is nothing to continue.", "again": "There is nothing to try again."}
PHRASES = {
    "go on": re.compile(r"continue|resume|go on|carry on|keep going|sigue|contin[uú]a|reanuda", re.IGNORECASE),
    "again": re.compile(r"try again|retry|do it again|otra vez|int[eé]ntalo de nuevo", re.IGNORECASE),
}
DONE = re.compile(r"(.+) \(ok(?:,[^)]*)?\)")  # a confirmed line that ran
FILLERS = {"okay", "ok", "please", "just", "now", "so", "hey", "freefall", "por", "favor", "ya", "pues"}  # around "continue": "okay continue", "please resume"
NOT_STEPS = {"say", "note", "inspect", "done", "task", "point"}


def kind(text: str) -> str | None:
    """"go on" or "again" when his whole sentence is one of the phrases, else None."""
    said = " ".join(w for w in re.sub(r"[.!?¡¿,]", " ", text).split() if w.lower() not in FILLERS)
    return next((k for k, p in PHRASES.items() if p.fullmatch(said)), None)


@dataclass
class Live:  # the planned task that is running
    brain: object
    key: int
    text: str
    before: tuple[str, ...]  # steps that ran in an earlier go at it


@dataclass
class Cut:  # a task that did not finish, and what ran
    text: str
    key: int
    ran: tuple[str, ...]
    app: str | None  # the app he was in
    at: float
    posting: str | None = None  # the step that was on its way when it was cut: it may or may not have happened


@dataclass
class Pause:
    start: float
    last: float  # his latest input
    newest: int  # the newest task when it began: another one means he asked for something else
    over: bool  # he took over: nothing goes on by itself
    talking: bool = False


class Resume:
    def __init__(self, session):
        self.s = session
        self.now, self.sleep = session.clock.now, asyncio.sleep
        self.active: Live | None = None
        self.cut: Cut | None = None
        self.pause: Pause | None = None
        self.waiter: asyncio.Task | None = None
        self.going: tuple[Cut, str] | None = None  # the cut task being started again, and what Claude is told
        self.last: str | None = None  # his last request, for "try again"
        self.maybe: str | None = None  # the step a new request cut off on its way; the next planned task is told

    # ------------------------------------------------------------- called by the session
    def begin(self, brain, task, ran) -> None:
        """A planned task starts. One that goes on after a cut is told so; any other request drops the cut one."""
        going, self.going = self.going, None
        if going is None:
            self._calm()
            self.cut = None
            if self.maybe:
                brain.feedback.append(REPLACED.format(self.maybe))
            self.maybe = None
        else:
            cut, note = going
            gone = f" The app he was in, {cut.app}, is not in front now; it may have closed." if cut.app != self._front() else ""
            brain.feedback.append(note + gone + (MAYBE.format(cut.posting) if cut.posting else ""))
        self.active = Live(brain, task.id, task.title, tuple(ran))

    def ended(self, key: int, problem) -> None:
        """A task ran to its end: a task that did not finish can be taken up again."""
        live, self.maybe = self.active, None
        if live and live.key == key:
            self.active, self.cut = None, self._cut(live) if problem else None

    def cut_short(self, key, replace: bool) -> None:
        """`Session.stop`: for good, the task can be taken up again; a new request replacing it just drops it."""
        live, s = self.active, self.s
        self.maybe = s.posting if replace else None  # read now: the step is forgotten once its task is cancelled
        if s.claude_ask and s.claude_ask.ended is None and not replace:  # "no, the other one" can still join it
            s.claude_ask.ended, s.claude_ask.status = self.now(), "stopped"
        if not replace:
            self._calm()
        if live and live.key == key:
            self.active = None
            if not replace:
                self.cut = self._cut(live)

    def told(self, ran) -> str | None:
        """What Claude is told about steps that ran, for a task taken up after a pause; None for any other start."""
        return "Already done before he took over, do not repeat it: " + "; ".join(ran) if self.going else None

    def talk(self) -> None:
        """He is saying something: the pause waits until his words are judged."""
        if p := self.pause:
            p.last, p.talking = self.now(), True

    async def nudge(self, bump: bool) -> bool:
        """He touched the Mac: a bump (movement alone) or he took over. True when a task takes it as a pause."""
        s, live, p = self.s, self.active, self.pause
        if p:
            if bump and not p.over:
                p.last, p.talking = self.now(), False
            elif not bump and not p.over:
                p.over = True
                await s.label(WAITS)
            return True
        if live is None or not self._running():
            return False
        if s.status != "Waiting for you":  # the mouse is how he answers a question: the question stays
            await self._pause(live, not bump)
        return True

    async def hear(self, text: str, local=None) -> dict | None:
        """"continue" and "try again". None when the words are for something else, and then they are
        remembered as his last request. `local` runs what the Mac can do itself with these words."""
        what, s = kind(text), self.s
        if what is None:
            self.last = text
            return None
        if s.guard_tripped() or instant.match(text, last_scroll=s.last_scroll, now=s.clock.now()) is not None:
            return None  # "keep going" after a scroll is the same scroll
        return await (self._go_on(local) if what == "go on" else self._again(local))

    # ------------------------------------------------------------- the pause
    async def _pause(self, live: Live, over: bool) -> None:
        s, cut = self.s, self._cut(live)
        await s.stop(False, replace=True)  # the step ends, nothing stays pressed
        now = self.now()
        self.cut, self.pause = cut, Pause(now, now, self._newest(), over)
        self.waiter = asyncio.create_task(self._wait(self.pause))
        await s.publish_tasks()
        await s.label(WAITS if over else PAUSED)

    async def _wait(self, p: Pause) -> None:
        s = self.s
        while self.pause is p:
            now = self.now()
            if s.current is not None or self._newest() != p.newest:  # a new request replaces the paused task
                self.pause = self.cut = None
            elif p.over:
                if now - p.start >= FRESH_S:
                    self.pause = None
                    await self.s.label("Listening")
                else:
                    await self.sleep(POLL_S)
            elif now - p.last >= (TALK_S if p.talking else IDLE_S):
                await (self._back() if self._front() == self.cut.app else self._give_up())  # he moved to another app
            elif now - p.start >= GIVE_UP_S:
                await self._give_up()
            else:
                await self.sleep(POLL_S)

    async def _back(self) -> None:
        try:
            await self._take_up(self.cut, BACK, self.now() - self.pause.last - LOOK_AFTER_S)
        except (ValueError, ProviderError) as exc:  # a mode that is gone, no Claude to ask
            await self.s.emit("error", code="resume", message=f"I could not go on: {exc}"[:300])
            await self.s.label("Listening")

    async def _give_up(self) -> None:
        s, self.pause = self.s, None
        s.tasks.note(WAITS, self.cut.key)
        await s.emit("error", code="paused", message=WAITS)
        await s.label("Listening")

    # ------------------------------------------------------------- "continue" and "try again"
    async def _go_on(self, local) -> dict:
        """A pause goes on; else a "Continue" button on the screen is pressed; else the unfinished task is taken up."""
        cut = self.cut
        if self._running():
            return {}
        if cut and self.pause:
            return await self._take_up(cut, BACK)
        if local is not None and await local():
            return {}
        if cut and self.now() - cut.at < FRESH_S:
            return await self._take_up(cut, GO_ON)
        await self.s.emit("error", code="resume", message=NOTHING["go on"])
        return {}

    async def _again(self, local) -> dict:
        s = self.s
        if local is not None and await local():  # a "Try Again" button on the screen
            return {}
        if self.last is None:
            await s.emit("error", code="resume", message=NOTHING["again"])
            return {}
        if s.current is not None or (s.job and not s.job.done()):
            await s.stop(False, replace=True)
        return await s.start(self.last)

    async def _take_up(self, cut: Cut, note: str, looked_s: float = 0.0) -> dict:
        s = self.s
        self._calm()
        self.going = cut, note
        s.fresh_after = s.clock.now() - looked_s  # a fresh look at the screen; a bump's resume takes one from just after his last touch
        try:
            return await s.start(cut.text, key=cut.key, ran=cut.ran)
        finally:
            self.going = None

    # ------------------------------------------------------------- small things
    def _running(self) -> bool:
        s, live = self.s, self.active
        return bool(live and s.current == live.key and s.job and not s.job.done())

    def _calm(self) -> None:
        self.pause = None
        if self.waiter and self.waiter is not asyncio.current_task():
            self.waiter.cancel()
        self.waiter = None

    def _front(self) -> str | None:
        return self.s.state.get("frontmost_app") or self.s.front

    def _newest(self) -> int:
        return max((t.id for t in self.s.tasks.list()), default=0)

    def _cut(self, live: Live) -> Cut:
        lines = (m.group(1) for e in live.brain.confirmed if (m := DONE.fullmatch(e)))
        ran = (*live.before, *(line for line in lines if line.split()[0] not in NOT_STEPS))
        return Cut(live.text, live.key, ran, self._front(), self.now(), self.s.posting)
