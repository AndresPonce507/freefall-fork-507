"""One utterance at a time: what runs while he talks, and what the final text decides.

Everything about one utterance lives in its own `Heard`, so a request said while the last one
still runs is judged on its own words (design note r2/wiring.md).
"""
from __future__ import annotations

import asyncio
import contextlib
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import takewhile

from .. import edit, reflex
from ..brain.opening import opening
from ..elements import ElementTable
from ..providers import get_provider
from . import joins, listen, shortcuts, side, typed
from .dispatch import CLICK_YES, DryRunOnly, counting, scripted
from .early import EarlyStart, Started, words
from .listen import (
    BUTTON_WAIT_S,
    JOIN_S,
    LIVE,
    NO_LEAD,
    NO_WORDS,
    PARTIAL_STOP,
    PRESSY,
    PUMP_END_S,
    PUMP_S,
    QUICK_S,
    SETTLE_S,
    STOP,
    Request,
    Screen,
    Step,
    Stream,
    corrects,
    harmless,
    is_request,
    point_line,
    says_dont,
    show_only,
    step,
    stop_words,
)
from .resume import kind

WAITING = "Waiting for you"


@dataclass
class Owed:
    """A scroll that began with one notch: the rest of the way follows once his words are settled."""

    index: int  # the clause
    words: tuple[str, ...]
    done: int  # pixels already scrolled
    at: str  # "X Y"


@dataclass
class Heard:
    uid: str | None
    t0: float  # when its first words came
    early: EarlyStart = field(init=False)
    text: str = ""
    last: float = 0.0  # when its newest words came (loop time)
    k: int = 0  # clauses that ran early, and the words and lines of them
    ran_words: list[tuple[str, ...]] = field(default_factory=list)
    ran_lines: list[str] = field(default_factory=list)
    app: str = ""  # the app he was in when his first words came
    agreed_run: list[str] = field(default_factory=list)
    carry: tuple[str, ...] = ()  # lines the request it joins had run
    owed: Owed | None = None
    turned: bool = False  # he changed words of a clause that ran: Claude gets the whole sentence
    sealed: bool = False  # its final text came
    handed: bool = False  # Claude has its answer
    ask_table: ElementTable | None = None
    timers: list[asyncio.TimerHandle] = field(default_factory=list)
    pump: asyncio.Task | None = None
    jobs: set[asyncio.Task] = field(default_factory=set)


class Ears(typed.Typed):
    def __init__(self, session):
        self.s = session
        self.closed: deque[str] = deque(maxlen=16)  # settled or replaced: nothing more is heard from them
        self.finals: set[asyncio.Task] = set()
        self.said_no: str | None = None  # the utterance whose first words already answered a question No
        self.ran_at: float | None = None  # when the newest instant command (not a button he named) ran or began
        self.lock = asyncio.Lock()  # one step at a time: an early step finishes before the final text decides
        self.began: tuple[str, str, str, tuple[str, ...], object] | None = None  # the words Claude was asked, all his words, the app he began in, the lines his clauses ran and the brain started for them
        self.shortcut: tuple[str, str, float, tuple | None] | None = None  # the newest one that ran or was learned: his words, app, when, the screen before it
        self.h = self._new(None)

    def _new(self, uid: str | None) -> Heard:
        h = Heard(uid, self.s.clock.now())
        self._fresh(h)
        return h

    def _fresh(self, h: Heard) -> None:
        h.early = EarlyStart(lambda text: self._ask(h, text), safe=lambda line: harmless(line, self._screen(h.ask_table)))

    async def _quiet(self, h: Heard) -> None:
        """Stop everything that was started early for this utterance. Steps that ran stay run."""
        for timer in h.timers:
            timer.cancel()
        h.timers = []
        await self._drop_asks(h)

    async def _drop_asks(self, h: Heard) -> None:
        work = [t for t in (h.pump, *h.jobs) if t and t is not asyncio.current_task()]
        for t in work:
            t.cancel()
        await asyncio.gather(*work, return_exceptions=True)
        h.pump = None
        await h.early.drop()

    async def drop(self) -> None:
        """He stopped it: everything goes, the open utterance is not heard again."""
        if self.h.uid:
            self.closed.append(self.h.uid)
        await self._quiet(self.h)
        work = [t for t in self.finals if t is not asyncio.current_task()]
        for t in work:
            t.cancel()
        await asyncio.gather(*work, return_exceptions=True)
        self.h = self._new(None)

    async def hear(self, uid, text, final, asked=()) -> None:
        if not (isinstance(uid, str) and isinstance(text, str) and isinstance(final, bool)):
            raise TypeError("invalid speech")
        text = joins.go_on(self.s, joins.new_words(listen.without_where(joins.overheard(text, self.s)), self.h, uid), self.h, uid)
        if uid in self.closed:  # after its final, or an utterance that was replaced
            return
        await self._dont(uid, text, final)
        if not final and self._stops(uid, text):  # a stop word, on its own, ends a running task at once
            await self.s.stop()
            with contextlib.suppress(ValueError):
                self.closed.remove(uid)  # what he says after "no" is still heard
            return
        if uid != self.h.uid:
            if self.h.uid:
                self.closed.append(self.h.uid)
            if not self.h.sealed:  # never settled: what it started early goes; a settled one is still being answered
                await self._quiet(self.h)
            self.h = self._new(uid)
        h = self.h
        if final:
            self.closed.append(uid)
            h.sealed = True
            for timer in h.timers:
                timer.cancel()
            if h.pump:
                h.pump.cancel()
            if self.said_no != uid and not listen.aside(self.s, h.t0, self.ran_at, text):  # a new request replaces the one before it; a No lets the one that asked go on
                await self._replace_finals()
            self._spawn(self.finals, self._final, h, text, asked)
        elif words(text) != words(h.text) and not self._older(h, text):
            h.text = text
            h.last = asyncio.get_running_loop().time()
            self._hear(h, text)

    def _waiting(self, uid) -> bool:
        return self.s.status == WAITING or uid == self.said_no  # or his words a moment ago answered it

    def _stops(self, uid, text: str) -> bool:
        said = stop_words(text)
        return said in PARTIAL_STOP and (self._busy() or self.s.current is not None) and not (self._waiting(uid) and said in NO_WORDS)

    async def _dont(self, uid, text: str, final: bool) -> None:
        """A countdown runs out in seconds: his first "no" or "wait" answers it, finished or not. A spoken yes approves nothing: he is told where the Yes is."""
        if self.s.status == WAITING and says_dont(text):
            self._no()
            self.said_no = uid
        elif final and self.s.status == WAITING and self.s.asking - counting and listen._YES.match(text.strip(" .,!?¡¿")):
            await self.s.emit("say", text=CLICK_YES)

    def _no(self) -> None:
        for key in tuple(self.s.asking):  # every question and countdown that is up: no spoken word ever approves
            self.s.resolve(key, False)

    @staticmethod
    def _older(h: Heard, text: str) -> bool:
        """A partial that arrived after a longer one: out of order."""
        new, cur = words(text), words(h.text)
        return len(new) < len(cur) and cur[: len(new)] == new

    @staticmethod
    def _spawn(group: set, fn, *args) -> None:
        task = asyncio.create_task(fn(*args))
        group.add(task)
        task.add_done_callback(group.discard)

    def _hear(self, h: Heard, text: str) -> None:
        h.app = h.app or self.s.front or ""
        for timer in h.timers:
            timer.cancel()
        parts = reflex.clauses(text)
        st = step(parts[0], self._screen()) if len(parts) == 1 else None
        if len(parts) > 1:
            waits = [(0.0, "first")]  # a clause another one follows is said
        elif st and st.kind == "scroll":
            waits = [(listen.first_wait(parts[0]), "first"), (SETTLE_S + 0.01, "rest")]  # one notch at once, the rest when the words stay
        else:
            waits = [(QUICK_S if st and st.kind == "quick" else SETTLE_S, "first")]
        loop = asyncio.get_running_loop()
        h.timers = [loop.call_later(wait, self._spawn, h.jobs, self._early_local, h, text, phase) for wait, phase in waits]
        self._head_start(h, text)

    def _head_start(self, h: Heard, text: str) -> None:
        """Claude starts on the words, unless the Mac can do all of them itself."""
        if kind(text) or listen.cut_off(text) or listen.fragment(self.s, h.t0, self.ran_at, text) or listen.not_a_request(text) or shortcuts.left(self, h, text):  # answered on the Mac, or remembered, or not said yet, or only where or how, or a stop or noise
            return
        parts = reflex.clauses(text)
        turned = h.turned or self._turned(h, parts)  # a clause that ran and grew: Claude gets the whole sentence now, but `_early_local` is the one to say so
        rest = parts if turned or not h.k else parts[h.k :]
        if any(step(c, self._screen()) is None for c in rest):  # something is left only Claude can do
            earlier = self._join(h, parts)
            h.carry = earlier.lines() if earlier else ()
            h.early.hear(self._tail(h, text, parts, earlier, turned))
            if h.pump is None or h.pump.done():
                h.pump = asyncio.create_task(self._pump(h))

    @staticmethod
    def _tail(h: Heard, text: str, parts: list[str], earlier: Request | None = None, turned: bool = False) -> str:
        """The words Claude is asked for: all of them, unless clauses already ran on the Mac; after a pause, the request before too."""
        own = text if h.turned or turned or not h.k else " ".join(parts[h.k :])
        return listen.merge(earlier.text, own) if earlier else own

    @staticmethod
    def _turned(h: Heard, parts: list[str]) -> bool:
        # A scroll's clause may grow ("scroll down" -> "scroll down a lot"): `_rest` runs the rest or lets this see it turn.
        grows = h.owed.index if h.owed else -1
        return any(i >= len(parts) or (i != grows and words(parts[i]) != w) for i, w in enumerate(h.ran_words))

    async def _early_local(self, h: Heard, text: str, phase: str) -> None:
        """A partial unchanged for a while: the clauses another one follows, or the one clause if it is alone."""
        parts = reflex.clauses(text)
        with contextlib.suppress(ValueError):
            async with self.lock:
                h.turned |= self._turned(h, parts)
                if h.sealed or h.turned or self._busy() or self._pointing(h, text):
                    return
                if h.owed and (phase == "rest" or len(parts) > 1):
                    await self._rest(h, parts)
                if phase == "rest":
                    return
                lone = len(parts) == 1
                for clause in parts[h.k : len(parts) - 1 or 1]:
                    st = step(clause, self._screen())
                    if st is None or not st.early:
                        return
                    lines = st.first if lone and st.first else st.lines
                    if not await self._clause(h, clause, lines, quiet=True, first=lines is st.first):
                        h.turned = bool(self.s.last_run)  # a step that failed says nothing; one that half ran must not be said again
                        return

    async def _rest(self, h: Heard, parts: list[str], *, final: bool = False) -> None:
        """The rest of a scroll that began with one notch: his words stayed the same, or his final text says how far."""
        o, h.owed = h.owed, None
        st = step(parts[o.index], self._screen()) if o.index < len(parts) else None
        if st is None or st.kind != "scroll" or st.dy * o.done <= 0:
            return  # he went another way: `_check_turn` tells Claude
        left = st.dy - o.done
        h.ran_words[o.index] = words(parts[o.index])
        line = f"scroll {o.at} 0 {left}"
        if left * o.done > 0 and harmless(line, self._screen()):
            await self._run(h, parts[o.index], [line], quiet=not final)

    async def _pump(self, h: Heard) -> None:
        """Run the harmless steps two early answers agree on, until he has said nothing new for PUMP_END_S."""
        loop = asyncio.get_running_loop()
        while loop.time() - h.last < PUMP_END_S:
            await asyncio.sleep(PUMP_S)
            if lines := h.early.agreed():
                with contextlib.suppress(ValueError):
                    async with self.lock:
                        await self._agreed(h, lines)

    async def _agreed(self, h: Heard, lines: list[str]) -> None:
        if h.sealed or self._pointing(h, h.text):
            return
        screen = self._screen(h.early.table)  # `#N` means what it meant when the answer was written
        quiet = list(takewhile(lambda line: harmless(line, screen), lines))
        if len(quiet) == len(lines) and not self._busy() and await self._run(h, h.text, quiet, h.early.table, quiet=True):
            h.agreed_run += quiet

    def _pointing(self, h: Heard, text: str) -> bool:
        """Claude would be asked for these words, with the request before them, only to show: nothing runs on the Mac."""
        parts = reflex.clauses(text)
        return show_only(self._tail(h, text, parts, self._join(h, parts)))

    def _busy(self) -> bool:
        return bool(self.s.job and not self.s.job.done())

    async def _run(self, h: Heard, text: str, lines: Sequence[str], table=None, *, quiet: bool = False) -> bool:
        ok = await self.s.run_local(text, lines, table, quiet=quiet)
        h.ran_lines += self.s.last_run
        return ok

    async def _clause(self, h: Heard, clause: str, lines: Sequence[str], *, quiet: bool = False, first: bool = False) -> bool:
        self.ran_at = listen.instant_at(clause, self.s)
        ok = await self._run(h, clause, lines, quiet=quiet)
        self.ran_at = self.ran_at and self.s.clock.now()
        if ok:
            h.k += 1
            h.ran_words.append(words(clause))
            if first:  # a scroll's first notch: the grown words that follow are `_rest`'s, not a turn
                _, x, y, _, dy = lines[0].split()
                h.owed = Owed(h.k - 1, words(clause), int(dy), f"{x} {y}")
            await self._drop_asks(h)  # Claude's answers asked before this ran do not know it
            self._fresh(h)
            h.agreed_run = []
            if not h.sealed:
                self._head_start(h, h.text)
        return ok

    def _ask(self, h: Heard, text: str) -> Started:
        s = self.s
        frame = s.ring.newest()
        if frame is None or scripted(s.cfg.provider):
            raise ValueError("nothing to ask with")
        table = h.ask_table = s.elements.for_frame(frame.width, frame.height)
        messages, images = opening(text, frame, table, app=s.front, cursor_px=s.pointer_px(frame),
                                   ran=(*h.carry, *h.ran_lines), hints=[*s.front_hints, *s.recent.hint()],
                                   guide=s.mode == "guide" or show_only(text))
        stream = get_provider(s.cfg.provider, s.cfg).stream(messages, images=images, max_tokens=s.cfg.max_tokens)
        return Started(text, frame, table, Stream(stream))

    def _screen(self, table=LIVE) -> Screen:
        s = self.s
        frame = s.ring.newest()
        w, h = (frame.width, frame.height) if frame else (0, 0)
        if table is LIVE:
            table = s.elements.for_frame(w, h) if frame else None
        menu = s.menu if s.menu_app == s.front else ()
        return Screen(w, h, table, menu, s.front, s.pointer_px(frame) if frame else None, s.last_scroll, s.clock.now())

    async def _final(self, h: Heard, text: str, asked=()) -> None:
        try:
            async with self.lock:  # a step he started early finishes first
                held = None if not typed.is_typed(h) and (self._swallow(h, text) or self._noise(h, text, asked)) else await self._decide(h, joins.new_words(text, h, h.uid), asked)
            if held:  # not finished: his rest may come
                await asyncio.sleep(JOIN_S)
                if self.h is h:
                    await listen.give_up(self.s, held)
        except ValueError as exc:
            await self.s.emit("error", code="dry_run_only" if isinstance(exc, DryRunOnly) else "task", message=str(exc)[:300])
        finally:
            if not h.handed:  # only this utterance's own early answers
                await h.early.drop()

    async def _decide(self, h: Heard, text: str, asked=()) -> Request | None:
        s, waiting, said = self.s, self._waiting(h.uid), stop_words(text)
        shortcuts.doubt(self, text, said in STOP)
        if said in STOP:
            return await self._stopped(said, waiting)
        if waiting and (text := self._answer(text)) is None:
            return None  # the question waits for his click: other words never take it away
        parts = reflex.clauses(text)
        if not parts:
            return None
        if h.owed and not h.turned:
            await self._rest(h, parts, final=True)
        h.turned |= self._turned(h, parts)
        if (h.k and not h.turned and h.k >= len(parts)) or await side.press(s, parts, self._screen()):
            return None  # everything already ran, or it was a media key sent beside the task
        if await s.resume.hear(text, lambda: self._local(h, parts)) is not None:  # "continue", "try again"
            return None
        earlier = None if asked else self._join(h, parts, waiting)
        if (held := self._hold(h, text, parts, earlier, asked)) is not None:
            return held
        if self._busy() or s.current is not None:
            await s.stop(False, replace=True)  # a new request replaces the one that is running
        # What he selected is not in a remembered run or a step the Mac finds alone: only Claude, asked with it.
        # Order: a task remembered word for word, what the Mac can do alone, a remembered task with a blank, Claude.
        if not asked and not earlier and await self._by_mac(h, text, parts):
            return None
        await self._claude(h, text, parts, asked, earlier)
        return None

    async def _stopped(self, said: str, waiting: bool) -> None:
        if waiting and said in NO_WORDS:
            self._no()  # alone, a don't word only answers the question No
        elif listen.running(self.s):  # with nothing to stop it is nothing
            await self.s.stop()

    def _noise(self, h: Heard, text: str, asked) -> bool:
        """Noise is nothing: Claude is not asked and the task that runs goes on. Only a yes to Claude's own question is more."""
        if not listen.noise(text):
            return False
        earlier = None if asked else self._join(h, reflex.clauses(text), self._waiting(h.uid))
        return not (earlier and earlier.status == "asked")

    def _swallow(self, h: Heard, text: str) -> bool:
        """Only where or how, for the instant command before: nothing to run, Claude is not asked, and a next fragment still belongs to it."""
        if listen.fragment(self.s, h.t0, self.ran_at, text):
            self.ran_at = self.s.clock.now()
            return True
        return False

    def _hold(self, h: Heard, text: str, parts: list[str], earlier: Request | None, asked) -> Request | None:
        """A lead-in alone ("I need you to") waits JOIN_S for the rest: Claude would only ask back."""
        if asked or typed.is_typed(h) or (earlier and earlier.brain) or not listen.cut_off(text):
            return None
        self.s.claude_ask = joins.chain(listen.hold(self._tail(h, text, parts, earlier), self.s.clock.now()), earlier)
        return self.s.claude_ask

    def _answer(self, text: str) -> str | None:
        """Words while a question waits. A don't word answers it No; a command of his own, or a correction, then goes on; a yes never answers."""
        body = NO_LEAD.sub("", text)
        new = corrects(body) or (not says_dont(body) and is_request(body))
        if not (new or says_dont(text) or not body.strip(" .,!?")):
            return None
        self._no()  # his click is the only yes
        return body if new else None

    async def _by_mac(self, h: Heard, text: str, parts: list[str]) -> bool:
        """Without Claude: "show me" points at the one control it names; else a remembered task, what the Mac finds, a task with a blank."""
        if show_only(text):
            line = point_line(text, self._screen())
            return bool(line) and await self.s.run_local(text, [line])
        return bool(
            await shortcuts.replay(self, h, text, exact=True)
            or (not h.turned and await self._local(h, parts))
            or (not h.turned and await shortcuts.replay(self, h, text, exact=False))
        )

    def _join(self, h: Heard, parts: list[str], answered: bool = False) -> Request | None:
        """The request his words after a pause belong to; only words that cannot stand alone join it (joins.py)."""
        s, r = self.s, self.s.claude_ask or (None if self._busy() else self.s.last_local)
        if r is None or h.ran_lines or (s.status == WAITING and not answered):
            return None
        earlier = joins.joined(r, " ".join(parts), h.t0, self._busy(), listen.window(parts, JOIN_S))
        fixes = not self._busy() and edit.fix(" ".join(parts), s.acted, s.clock.now())  # "no I meant Saturday": the Mac retypes the piece itself
        return None if earlier is None or fixes or self._alone(parts) else earlier

    def _alone(self, parts: list[str]) -> bool:
        """The Mac can do every clause without Claude."""
        screen = self._screen()
        return bool(parts) and all(step(c, screen) or (i and PRESSY.match(c)) for i, c in enumerate(parts))

    async def _local(self, h: Heard, parts: list[str]) -> bool:
        """Do what is left on the Mac alone, clause after clause. False: Claude must have the rest."""
        rest = parts[h.k :]
        if not self._alone(rest):
            return False
        stale = None
        for i, clause in enumerate(rest):
            st = await self._find(clause, i > 0, stale)
            if st is None:
                return False
            if st.why:
                await self.s.emit("error", code="instant", message=st.why)
                return True
            stale = self.s.elements.latest if any(line.startswith("open ") for line in st.lines) else None
            if not await self._clause(h, clause, st.lines):
                if (p := self.s.problem) and p.code == "missing":  # no app or folder by that name: Claude gets it, told so
                    h.ran_lines.append(p.words)
                    return False
                return True  # why it failed was told in one sentence
        return True

    async def _find(self, clause: str, wait: bool, stale: ElementTable | None) -> Step | None:
        """The clause matched on the list as it is now; later ones wait up to BUTTON_WAIT_S for their button."""
        store, loop = self.s.elements, asyncio.get_running_loop()
        end = loop.time() + BUTTON_WAIT_S
        while True:
            seen = store.latest
            st = step(clause, self._screen(None if stale is not None and seen is stale else LIVE))
            left = end - loop.time()
            if st is not None or not wait or left <= 0:
                return st
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(left):
                    await store.next_table(seen)

    async def _claude(self, h: Heard, text: str, parts: list[str], asked=(), earlier: Request | None = None) -> None:
        tail = self._tail(h, text, parts, earlier)
        started, h.handed = h.early.take(tail), True
        if started is not None and (asked or h.early.ran != tuple(h.agreed_run)):
            await started.turn.cancel()  # it did not have his text, or a step it was going to skip did not run
            started = None
        carry = earlier.lines() if earlier else ()
        before = self.s.claude_ask
        await self.s.start(tail, first=started, ran=(*carry, *h.ran_lines), asked=asked)
        ask = self.s.claude_ask
        keep = not (earlier or asked or h.turned or h.agreed_run) and ask is not before and ask is not None
        self.began = (tail, text, h.app or self.s.front or "", tuple(h.ran_lines), ask.brain) if keep else None
        joins.chain(self.s.claude_ask, earlier)

