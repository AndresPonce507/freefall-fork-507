"""The planner loop.

Per turn: take the newest frame, build context, stream the model, parse each
complete line and push it onto a dispatch queue while the model keeps
writing. A single dispatcher task runs safety -> executor in order. After the
stream ends, wait for the screen to react, then start the next turn with the
newest frame, held modifiers and confirmed commands.
"""
from __future__ import annotations

import asyncio
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Callable, TextIO, Protocol

from .. import recipes
from ..act.events import HeldState, OSEvent
from ..act.executor import ExecResult
from ..act.mapping import Mapping
from ..clock import ActionTiming, SessionClock
from ..commands import GUIDE_VERBS, MUTATING, Command, LineParser, Rejected, coordinate_space, quote
from ..decide import base as dq
from ..decide.base import Decider
from ..providers.base import Ended, Provider
from ..safety.gate import SafetyGate, Verdict
from ..safety.killswitch import KillSwitch
from ..tasks import TaskStore
from ..telemetry import Telemetry
from ..types import Frame
from . import first_word, settle, steps
from .after import Afterwards, typed
from .done import DoneChecks, same_app  # noqa: F401  (same_app: tests and callers import it from here)
from .pointing import Pointing
from .seek import VERBS as SEEK_VERBS, Seeking
from .opening import opening


@dataclass
class BrainConfig:
    max_turns: int = 12
    max_seconds: float = 300.0
    max_tokens: int = 1500
    frames_per_turn: int = 1
    app_response_timeout_s: float = 1.5
    dry_run: bool = True
    verify_done: bool = True
    done_threshold: float = 0.5  # step_done below this: keep going, or report unverified
    # After a turn that acted but did not say done, ask step_done about the
    # whole task while the next planner turn starts; at or above this the task
    # ends verified and that turn's commands never run. None disables it.
    early_done_threshold: float | None = 0.8
    replan_check: bool | None = None  # default: on in live mode only
    replan_min_area: float = 0.02  # changes smaller than this share of the frame never trigger needs_replan
    show_events: bool = True
    # How the planner writes X Y: "auto" (the provider's convention), "pixels"
    # or "norm1000" (a 0-1000 grid, converted to the frame's pixels).
    coordinate_space: str = "auto"
    # Guide mode: the teaching prompt, and every line outside GUIDE_VERBS is
    # refused here before the safety gate or the client sees it. A turn that
    # does not ask to inspect ends the run: the user acts next.
    guide: bool = False
    # Background mode: input goes to one app's pid, so global shortcuts
    # (Spotlight, the app switcher) never reach the system. They are refused
    # here with feedback to use `open "App"`, and the rest of that turn is
    # skipped: its typing would land in the target app instead.
    background: bool = False


USER = "user input"  # the default reason of `interrupt`: he took over
USER_NOTE = "The user interrupted; re-check the screen before acting."

# Shortcuts the system handles, not the app in front (macOS names).
GLOBAL_COMBOS = [
    {"cmd", "space"}, {"cmd", "option", "space"}, {"control", "space"},
    {"cmd", "tab"}, {"cmd", "shift", "tab"},
]


def global_shortcut(cmd: Command) -> bool:
    """True for a `press` of a system-wide shortcut such as cmd+space."""
    if cmd.verb != "press":
        return False
    keys = {k.removeprefix("right") if k.startswith("right") and k != "right" else k for k in cmd.args["keys"]}
    return keys in GLOBAL_COMBOS


@dataclass
class RunResult:
    status: str  # done | asked | unverified | max_turns | timeout | stopped | error
    summary: str = ""
    turns: int = 0
    commands: int = 0
    timings: list[ActionTiming] = field(default_factory=list)
    error: str | None = None
    verified_p: float | None = None  # step_done probability when the model said done


class Printer:
    def __init__(self, clock: SessionClock, out: TextIO | None = None):
        self.clock = clock
        self.out = out or sys.stdout

    def __call__(self, msg: str) -> None:
        self.out.write(f"[{self.clock.now():7.3f}] {msg}\n")
        self.out.flush()

    def raw(self, msg: str) -> None:
        self.out.write(msg + "\n")
        self.out.flush()


def _mono_to_session(clock: SessionClock, mono: float | None) -> float | None:
    return None if mono is None else clock.from_mono(mono)


class FrameSource(Protocol):
    def latest(self, n: int = 1) -> list[Frame]: ...
    def newest(self) -> Frame | None: ...
    async def wait_first(self, timeout: float = 5) -> Frame | None: ...
    async def wait_change_after(self, t: float, timeout: float) -> Frame | None: ...


class CommandSink(Protocol):
    held: HeldState
    killswitch: KillSwitch
    async def execute(self, cmd: Command, frame: Frame | None) -> ExecResult: ...
    def release_all(self) -> list[OSEvent]: ...


class Brain(DoneChecks, Pointing, Seeking, Afterwards):
    def __init__(
        self,
        *,
        provider: Provider,
        decider: Decider | None,
        ring: FrameSource,
        executor: CommandSink,
        gate: SafetyGate,
        clock: SessionClock,
        telemetry: Telemetry | None = None,
        tasks: TaskStore | None = None,
        killswitch: KillSwitch | None = None,
        config: BrainConfig | None = None,
        printer: Printer | Callable[[str], None] | None = None,
        cursor: Callable[[], tuple[float, float]] | None = None,
        ax_chain: Callable[[float, float], list] | None = None,
        user_idle: Callable[[], float] | None = None,
        pointer=None,
        elements=None,
        menu=None,
    ):
        self.provider = provider
        # Pointer lane for `point "..."` lines; None = not available here.
        self.pointer = pointer
        # Accessibility element tables from the client (elements.ElementStore);
        # None = no tables here, coordinates only.
        self.elements = elements
        # The front app's menu shortcuts for the guard: a list of items, or a
        # function giving the current app's (a list is dropped once `open` runs).
        self.menu = menu
        self.table = None  # the table shown to the model this turn
        self.decider = decider
        self.ring = ring
        self.space = coordinate_space(provider, (config or BrainConfig()).coordinate_space)
        self.executor = executor
        self.gate = gate
        self.clock = clock
        self.telemetry = telemetry
        self.tasks = tasks or TaskStore()
        self.killswitch = killswitch or executor.killswitch
        self.cfg = config or BrainConfig()
        self.print = printer or Printer(clock)
        self.cursor = cursor
        self.cursor_in: Callable[[Frame], tuple[int, int] | None] | None = None  # a client's frames carry no display: this maps its pointer
        self.tips: Callable[[], list[str]] | None = None  # the front app's tips, asked each turn
        self.ax_chain = ax_chain
        self.user_idle = user_idle
        self.confirmed: list[str] = []
        self.feedback: list[str] = []
        self.transcript: list[str] = []
        self.hints: list[str] = []
        self.timings: list[ActionTiming] = []
        self.extra_images: list[Frame] = []
        self.interrupted = asyncio.Event()
        self.reasons: list[str] = []  # why it was interrupted, told to the next turn
        self.task_from_partial = False
        self._done_summary: str | None = None
        self._last_dispatch_t: float | None = None
        self._last_cmd: Command | None = None  # the mutating command that set it
        self._watchers: list[asyncio.Task] = []  # app-response clocks, outlive their turn
        self._hold: asyncio.Event | None = None  # set = the next turn's commands may run
        self._turn_mutated = False
        self.last_point = None  # PointResult of the last `point` line
        self._inspected = False  # guide: this turn asked to inspect, so another turn follows
        self._showed = False  # guide: this turn had a line that was not refused
        self._refused_turn = False  # background: a global shortcut was refused, skip the rest of the turn
        self._opened: str | None = None  # name of the last `open "..."` that ran
        self._missing = False  # a named line found no element: the rest of that turn is skipped
        self._misses = 0  # names in a row that were not on the screen
        self._ran = self._waited = self._seen = 0  # steps that ran; the one waited for; lists received before the last
        self._field_cmd: Command | None = None  # the step that put the cursor where a plain `type` goes
        self._page = settle.Page()  # waits for a page's list before a model call
        self._answers = steps.Answers()  # the answer before this one, for the echo check
        self._steps: list[str] = []  # the steps that ran, as lines that find their element again
        self._repeatable = True  # False once a step ran that cannot be repeated, or one did not run
        self._prose_turns = 0  # replies in a row with prose and no command
        self._prose = ""
        self.said: list[str] = []  # say lines, in order (guide answers, follow-up context)
        # Verbs this turn ran (refused and denied lines included): a turn of
        # only say (and note/task) lines is a question to the user.
        self._turn_verbs: list[str] = []

    # ------------------------------------------------------------------ utils
    def _log(self, type_: str, **fields) -> None:
        if self.telemetry:
            self.telemetry.event(type_, **fields)

    def interrupt(self, reason: str = USER) -> None:
        """Stop the running turn (any thread). `reason` is told to the next turn as it is:
        the default means the user took over; a sentence says what really happened;
        `needs_replan` adds nothing, it wrote its own feedback."""
        self.reasons.append(reason)
        self.interrupted.set()
        self._log("interrupt", reason=reason)

    @property
    def steps(self) -> tuple[str, ...] | None:
        """The run as lines that can be repeated (`press "Reply"`), None when any step cannot be."""
        return recipes.steps(self._steps) if self._repeatable else None

    def _note_step(self, cmd: Command, ok: bool, lists: tuple = ()) -> None:
        if cmd.verb in MUTATING:
            line = steps.repeatable(cmd, *lists) if ok else None
            self._repeatable &= line is not None
            self._steps += [line] if line else []

    def _stopping(self) -> bool:
        return self.killswitch.stopped or self.interrupted.is_set()

    def _menu(self) -> Sequence[dict]:
        """The front app's menu items for the guard; a fixed list is dropped once `open` ran."""
        if callable(self.menu):
            return self.menu()
        return () if self._opened is not None else self.menu or ()

    def _guard_args(self, frame: Frame, after: Command | None) -> dict:
        """What the guard needs besides the line: the front app, the newest list, the step before, the menu."""
        table = getattr(self.elements, "latest", None)  # not the list the answer was written for
        table = table if table is not None and table.fits(frame.width, frame.height) else None
        if after is not None and after.verb in steps.KEEP_FIELD and self._field_cmd is not None:
            after = self._field_cmd  # typed text goes where the step that placed the cursor put it
        return {"app": self.frontmost_app(), "table": table, "after": after, "menu": self._menu()}

    def add_utterance(self, text: str) -> None:
        """Final transcript. If the task started from a partial, upgrade it."""
        self.transcript.append(text)
        if self.task_from_partial and getattr(self, "task", None):
            self.task_from_partial = False
            if text.strip() != self.task.strip():
                self.feedback.append(f"The user finished speaking; full request: {text!r}")
                self.task = text

    def _cursor_px(self, frame: Frame) -> tuple[int, int] | None:
        if self.cursor_in:
            return self.cursor_in(frame)
        if not self.cursor or frame.display is None:
            return None
        try:
            gx, gy = self.cursor()
        except Exception:
            return None
        return Mapping.for_frame(frame).to_shot(gx, gy)

    def _hints(self) -> list[str]:
        return [*self.hints, *(self.tips() if self.tips else ())]

    async def _decide(self, questions, *, text: str, images=()) -> list | None:
        if self.decider is None:
            return None
        t0 = time.perf_counter()
        try:
            answers = await asyncio.wait_for(self.decider.decide(questions, text=text, images=list(images)), 8.0)
        except Exception as exc:
            self.print(f"decide {','.join(q.name for q in questions)} failed: {type(exc).__name__}: {str(exc)[:120]}")
            self._log("decision_error", questions=[q.name for q in questions], error=str(exc)[:300])
            return None
        ms = (time.perf_counter() - t0) * 1000
        self._log(
            "decision",
            backend=getattr(self.decider, "name", ""),
            ms=round(ms, 1),
            answers=[{k: v for k, v in a.__dict__.items() if v is not None} for a in answers],
        )
        return answers

    # ---------------------------------------------------------------- dispatch
    async def _bind(self, cmd: Command) -> Command | None:
        """A named line as the element command on the newest list when its turn comes (waiting for its button).
        Refused or stopped: the line as it was. No single element fits: None, and Claude is told which name."""
        if self.refuses(cmd) or self._stopping():
            return cmd
        await self._fresh()
        bound = await steps.bind_named(cmd, self.elements, self._stopping, self._seen) if self.elements is not None else None
        if bound is None and not self._stopping():
            self._missing, self._repeatable = True, False
            self._misses += 1
            if self._misses >= steps.MISSES:
                self.killswitch.trigger(steps.gone(cmd))
            self.confirmed.append(f"{cmd.raw} (not found)")
            self.feedback.append(steps.missing(cmd))
            self.print(f"  NOT FOUND {cmd.raw}")
        return bound

    async def _fresh(self) -> None:
        """Once after each step that ran: wait (a moment) for an element list read after it."""
        if self._ran > self._waited and self.elements is not None and not self.cfg.dry_run:
            self._waited = self._ran
            await steps.fresh(self.elements, self._seen, self._stopping)

    def refuses(self, cmd: Command) -> bool:
        """Guide mode never acts: True for every line it does not allow.
        Background mode: True for global shortcuts and the rest of their turn."""
        if self.cfg.background and (self._refused_turn or global_shortcut(cmd)):
            return True
        return self.cfg.guide and cmd.verb not in GUIDE_VERBS

    def _refuse(self, cmd: Command, timing: ActionTiming, assessment: asyncio.Task | None) -> None:
        if assessment is not None:
            assessment.cancel()
        timing.dispatched_t = self.clock.now()
        timing.extra["verdict"] = "deny"
        if not self.cfg.guide:
            # Background: never a `done` from a turn whose plan could not run.
            if self._refused_turn:
                self.confirmed.append(f"{cmd.as_written} (skipped: an earlier line was refused)")
            else:
                self._refused_turn = True
                self.confirmed.append(f"{cmd.as_written} (refused: background mode)")
                self.feedback.append(
                    f"{cmd.as_written} refused: in Background mode keys reach only the app in front, so system "
                    "shortcuts like Spotlight (cmd+space) and the app switcher (cmd+tab) do nothing. "
                    'To launch or switch to an app write open "App Name". The rest of that turn was skipped.')
                self.print(f"  REFUSED {cmd.raw}: background mode")
                self._log("background_refused", line=cmd.raw)
            self._finish_timing(timing)
            return
        self.confirmed.append(f"{cmd.as_written} (refused: guide mode never acts)")
        self.feedback.append(f"{cmd.as_written} refused: Guide mode never acts. Show it with point, circle or arrow "
                             "and let the user do it.")
        self.print(f"  REFUSED {cmd.raw}: guide mode")
        self._log("guide_refused", line=cmd.raw)
        self._finish_timing(timing)

    async def _dispatch(self, cmd: Command, timing: ActionTiming, frame: Frame, assessment: asyncio.Task | None = None) -> None:
        if self._stopping():
            self._note_step(cmd, False)
            self.confirmed.append(f"{cmd.as_written} (skipped: interrupted)")
            if assessment is not None:
                assessment.cancel()
            return
        self._turn_verbs.append(cmd.verb)
        if self.refuses(cmd):
            self._note_step(cmd, False)
            self._refuse(cmd, timing, assessment)
            return
        self._showed = True
        self._inspected |= cmd.verb == "inspect"
        cmd = self._snap(cmd)
        if cmd.verb == "point":
            if assessment is not None:
                assessment.cancel()  # each line the pointer returns is gated on its own
            await self._point(cmd, timing, frame)
            return
        if cmd.verb == "note":
            self.tasks.note(cmd.args["text"])
        elif cmd.verb == "task":
            self._task_cmd(cmd)
        elif cmd.verb == "say":
            self.print(f'say: "{cmd.args["text"]}"')
            self.said.append(cmd.args["text"])
        elif cmd.verb == "inspect":
            self._inspect(cmd, frame)
        elif cmd.verb == "done":
            self._done_summary = cmd.args["text"] or "done"
        elif cmd.verb in SEEK_VERBS:
            await self._fresh()  # look at the list after the last step, not the one before it
            return await self._seek(cmd, frame, timing)

        if assessment is None:
            if not steps.list_free(cmd, self._last_cmd):
                await self._fresh()
            context = f"Task: {self.task}\nRecent: {'; '.join(self.confirmed[-4:])}"
            assessment = asyncio.ensure_future(self.gate.assess(cmd, frame, context, **self._guard_args(frame, self._last_cmd)))
        asked = (first := await assessment).action == "confirm"  # he had to say yes: not remembered
        verdict: Verdict = await self.gate.finalize(cmd, first)
        timing.extra["verdict"] = verdict.action
        if verdict.risk is not None:
            timing.extra["risk"] = round(verdict.risk, 3)
            timing.extra["risk_ms"] = round(verdict.decision_ms or 0, 1)
            timing.extra["risk_backend"] = verdict.backend
        if verdict.action == "deny":
            self._note_step(cmd, False)
            timing.dispatched_t = self.clock.now()
            self.confirmed.append(f"{cmd.as_written} (denied: {verdict.reason})")
            self.print(f"  DENIED {cmd.raw}: {verdict.reason}")
            self._finish_timing(timing)
            return
        seen = getattr(self.elements, "received", 0)
        lists = (self.table, getattr(self.elements, "latest", None))  # the list the step runs on, before it changes
        if self._stopping():  # thrown away while it waited for its check: it never runs
            return await Brain._dispatch(self, cmd, timing, frame)
        if self._hold_for_choice(cmd, timing):
            return
        res = await self.executor.execute(cmd, frame)
        self._note_step(cmd, res.error is None and not asked, lists)
        timing.dispatched_t = res.posted_t if res.posted_t is not None else self.clock.now()
        if cmd.verb in MUTATING and res.posted_t is not None:  # a step that never posted is not booked: the same line may run again
            self._last_dispatch_t, self._last_cmd, self._seen, self._ran = timing.dispatched_t, cmd, seen, self._ran + 1
            if res.error is None:
                self._misses = 0
            self._field_cmd = steps.field_after(cmd, self._field_cmd, res.error is None, res.typed_into)
            self._typed = typed(cmd, res, lists)
        self._after(cmd, res, verdict, timing)

    def _report(self, cmd: Command, events: list[OSEvent], verdict: Verdict, timing: ActionTiming) -> None:
        gate = verdict.action
        if verdict.risk is not None:
            gate += f" risk={verdict.risk:.2f} ({verdict.backend}, {verdict.decision_ms:.0f} ms)"
        if verdict.action == "confirm":
            gate += f" [{verdict.reason}]"
        evs = " ".join(e.describe() for e in events if e.kind != "sleep")
        if self.cfg.show_events and evs:
            prefix = "would post" if self.cfg.dry_run else "posted"
            self.print(f"  {prefix}: {evs}")
        self.print(f"  gate: {gate} | {timing.format()}")

    def _finish_timing(self, timing: ActionTiming) -> None:
        self.timings.append(timing)

    def _task_cmd(self, cmd: Command) -> None:
        op = cmd.args["op"]
        if op == "add":
            t = self.tasks.add(cmd.args["text"])
            self.feedback.append(f"task #{t.id} added ({t.status})")
        elif op == "activate":
            ok = self.tasks.activate(cmd.args["id"])
            self.feedback.append(f"task #{cmd.args['id']} {'activated' if ok else 'not found'}")
        elif op == "done":
            ok = self.tasks.done(cmd.args["id"])
            self.feedback.append(f"task #{cmd.args['id']} {'done' if ok else 'not found'}")

    # -------------------------------------------------------------- app watch
    async def _watch_app_response(self, timing: ActionTiming) -> None:
        if timing.dispatched_t is None:
            return
        f = await self.ring.wait_change_after(timing.dispatched_t, self.cfg.app_response_timeout_s)
        if f is not None:
            timing.app_response_t = f.t
            timing.extra["app_frame_seq"] = f.seq

    # ------------------------------------------------------------------- turn
    async def _turn(self, turn: int) -> tuple[int, bool]:
        """Run one planner turn. Returns (#commands, stopped_early)."""
        frames = self.ring.latest(self.cfg.frames_per_turn)
        frame = frames[-1]
        # The table read for this frame; none when the client sends none or its newest is for another frame size.
        self.table = table = await self.elements.wait_for(frame.seq, frame.width, frame.height) if self.elements else None
        request_t = self.clock.now()
        obs_t = max(frame.t, frame.meta.get("verified_t", frame.t))
        # feedback clock: this request includes the frames that showed earlier effects
        for t in self.timings:
            if t.app_response_t is not None and t.feedback_t is None and t.extra.get("app_frame_seq", 1 << 30) <= frame.seq:
                t.feedback_t = request_t
        a = self.tasks.active()
        messages, images = opening(
            self.task, frame, table,
            app=self.frontmost_app(),
            cursor_px=self._cursor_px(frame),
            frames=frames,
            extra_images=self.extra_images,
            look=self._inspected,
            turn=turn,
            max_turns=self.cfg.max_turns,
            held=self.executor.held.describe(),
            confirmed=self.confirmed,
            feedback=self.feedback,
            tasks_summary=self.tasks.summary(),
            notes=self.tasks.notes(a.id if a else None),
            transcript=self.transcript,
            hints=self._hints(),
            dry_run=self.cfg.dry_run,
            space=self.space,
            pointer=self.pointer is not None and not self.cfg.guide,
            guide=self.cfg.guide,
            background=self.cfg.background,
        )
        context = messages[1].record or messages[1].content
        self._inspected, self.feedback, self.extra_images = False, [], []
        self.print(
            f"turn {turn}: frame #{frame.seq} age {1000 * (request_t - obs_t):.0f} ms, "
            f"{frame.width}x{frame.height}, {len(frame.jpeg) // 1024} KB -> {self.provider.name}"
        )
        self._log("turn", turn=turn, frame_seq=frame.seq, frame_t=frame.t, request_t=request_t, context=context,
                  elements=None if table is None else len(table), nothing=getattr(table, "nothing", None))

        def new_parser() -> LineParser:
            return LineParser(width=frame.width, height=frame.height, space=self.space, elements=None if messages[1].bare else table or None)

        parser = new_parser()
        queue = self._answers.queue(frame, table, live=not self.cfg.dry_run)
        n_cmds = 0
        watchers: list[asyncio.Task] = []

        async def dispatcher() -> None:
            prev = None
            while True:
                item = await queue.get()
                if item is None:
                    return
                cmd, timing, assessment, ran = item
                if self._missing:
                    self.confirmed.append(f"{cmd.as_written} (skipped: an earlier name was not found)")
                    if assessment is not None:
                        assessment.cancel()
                    continue
                if prev is not None and settle.pauses(prev):
                    await self._settle()  # a later line may depend on what the last one did
                if assessment is not None and ran != self._ran and not self.cfg.dry_run:
                    assessment.cancel()  # judged before a step ran: judge it on the screen it runs on
                    assessment = None
                if self._hold is not None:
                    await self._hold.wait()  # an overlapped step_done may still end the task
                if cmd.verb == "named" and (cmd := await self._bind(cmd)) is None:
                    continue
                ran = self._ran
                await self._dispatch(cmd, timing, frame, assessment)
                if cmd.verb in MUTATING and self._ran > ran:
                    self._turn_mutated, prev = True, cmd
                    if not self.cfg.dry_run:
                        w = asyncio.create_task(self._watch_app_response(timing))
                        watchers.append(w)
                        self._watchers.append(w)

        assessments = []
        disp_task = asyncio.create_task(dispatcher())
        replan_task = None
        replan = self.cfg.replan_check if self.cfg.replan_check is not None else not self.cfg.dry_run
        if replan and not self.cfg.guide:
            replan_task = asyncio.create_task(self._replan_watch(request_t))
        stream = self.provider.stream(messages, images=images, max_tokens=self.cfg.max_tokens)
        line_start: float | None = None
        stopped = False
        text_parts: list[str] = []
        retried = False

        done_queued = False
        last: Command | None = None  # the mutating line before the one being read

        def handle(parsed: list, now: float, ls: float | None) -> None:
            nonlocal n_cmds, done_queued, last
            headers_t = _mono_to_session(self.clock, getattr(getattr(self.provider, "timing", None), "headers_at", None))
            for p in parsed:
                if done_queued:
                    # `done`, or a refused line, ends the turn: the lines written after it never run.
                    self.print(f"ignored after done or a refused line: {p.raw}")
                    self._log("after_done", turn=turn, raw=p.raw)
                    continue
                if isinstance(p, Rejected):
                    self.print(f"rejected: {p.raw!r} ({p.reason})")
                    self.feedback.append(f"rejected {p.raw!r}: {p.reason}")
                    self._log("rejected", raw=p.raw, reason=p.reason)
                    done_queued = True
                    continue
                n_cmds += 1
                t = ActionTiming(
                    turn=turn,
                    index=n_cmds,
                    command=p.raw,
                    frame_t=obs_t,
                    request_t=request_t,
                    headers_t=headers_t,
                    line_start_t=ls if ls is not None else now,
                    line_done_t=now,
                )
                self.print(f"cmd {turn}.{n_cmds}  {p.raw}")
                assessment = None
                if p.verb != "named" and last is None:
                    # Only the first step is judged now: the rest (and what follows a named line) when its turn comes.
                    context = f"Task: {self.task}\nRecent: {'; '.join(self.confirmed[-4:])}"
                    assessment = asyncio.create_task(self.gate.assess(p, frame, context, **self._guard_args(frame, self._last_cmd)))
                    assessments.append(assessment)
                if p.verb in MUTATING or p.verb == "named":
                    last = p
                queue.put_nowait((p, t, assessment, self._ran))
                if p.verb == "done":
                    done_queued = True

        try:
            while True:
                try:
                    async for chunk in first_word.within(stream, not retried):
                        now = self.clock.now()
                        text_parts.append(chunk)
                        if self._stopping():
                            stopped = True
                            break
                        if line_start is None and chunk.strip():
                            line_start = now
                        if "\n" in chunk:
                            parsed = parser.feed(chunk)
                            handle(parsed, now, line_start)
                            line_start = now if parser.buffer.strip() else None
                        else:
                            parser.feed(chunk)
                    else:
                        handle(parser.flush(), self.clock.now(), line_start)
                    break
                except Exception as exc:
                    if retried or n_cmds or isinstance(exc, Ended):  # a final error: asking again changes nothing
                        raise
                    # An error before the first line may pass: ask once more, never twice.
                    retried = True
                    self.print(f"provider error, asking again: {type(exc).__name__}: {str(exc)[:200]}")
                    self._log("provider_retry", error=str(exc)[:500])
                    await self._close(stream)
                    stream = self.provider.stream(messages, images=images, max_tokens=self.cfg.max_tokens)
                    parser = new_parser()
                    text_parts, line_start = [], None
            queue.put_nowait(None)
            await disp_task
            if told := queue.finish(self._turn_mutated):  # the same answer on a screen that did not change
                (self.killswitch.trigger if queue.over else self.feedback.append)(told)
        except (asyncio.CancelledError, Exception) as exc:
            if isinstance(exc, Exception):
                self.print(f"provider error: {type(exc).__name__}: {str(exc)[:300]}")
                self._log("provider_error", error=f"{type(exc).__name__}: {exc}"[:500])
            children = [disp_task, *assessments, *watchers]
            for child in children:
                child.cancel()
            await asyncio.gather(*children, return_exceptions=True)
            stopped = True  # close the model stream below
            raise
        finally:
            if replan_task:
                replan_task.cancel()
            if stopped:
                await self._close(stream)
        pt = getattr(self.provider, "timing", None)
        ttft = None
        if pt is not None and pt.first_token_at is not None:
            ttft = (pt.first_token_at - pt.request_start) * 1000
        self._log(
            "turn_done",
            turn=turn,
            commands=n_cmds,
            text="".join(text_parts),
            prose=parser.prose[-5:],
            ttft_ms=ttft,
            input_tokens=getattr(pt, "input_tokens", None),
            output_tokens=getattr(pt, "output_tokens", None),
            hidden_tokens=getattr(pt, "hidden_tokens", None),
        )
        self._prose = " ".join(parser.prose)[:200] if n_cmds == 0 else ""
        if n_cmds == 0:
            self.feedback.append("Your last reply had no valid command lines. Reply with commands only.")
            if parser.prose:
                self.print(f"model prose (ignored): {parser.prose[-1][:160]!r}")
        # App-response watchers keep running into the next turn: they only
        # fill in clocks, and the loop waits for the screen to react itself.
        return n_cmds, stopped

    @staticmethod
    async def _close(stream) -> None:
        if aclose := getattr(stream, "aclose", None):
            try:
                await aclose()
            except Exception:
                pass

    async def _say(self, turn: int, text: str) -> None:
        cmd = Command("say", {"text": text}, f"say {quote(text)}")
        now = self.clock.now()
        await self._dispatch(cmd, ActionTiming(turn, 0, cmd.raw, now, now, now, now, now), self.ring.newest())

    def _asked(self) -> bool:
        """This turn only said something (no action, wait, pointing, inspecting or done), or ends on a question he must answer."""
        v = self._turn_verbs
        return "say" in v and (set(v) <= {"say", "note", "task"} or (not self._refused_turn and v[-1] == "say" and "inspect" not in v and self.said[-1].rstrip().endswith("?")))

    async def _replan_watch(self, request_t: float) -> None:
        """Mid-stream stale-plan detection: an unexpected screen change (not
        right after our own action) triggers a `needs_replan` question."""
        checked_seq = 0
        base = self.ring.newest()  # what the planner was shown
        while True:
            await asyncio.sleep(0.1)
            f = self.ring.newest()
            if f is None or not f.changed or f.t <= request_t or f.seq <= checked_seq:
                continue
            if self._last_dispatch_t is not None and f.t - self._last_dispatch_t < 1.0:
                continue
            checked_seq = f.seq
            if self._small_change(f, base):
                continue  # a caret, a counter, the pointer: not a stale plan
            plan = "; ".join(self.confirmed[-6:]) or self.task
            answers = await self._decide([dq.needs_replan()], text=f"Task: {self.task}\nPlan so far: {plan}", images=[f])
            if answers and (answers[0].probability or 0) >= 0.6:
                self.print(f"needs_replan p={answers[0].probability:.2f}: stopping this turn")
                self.feedback.append("The screen changed unexpectedly; re-plan from the new screenshot.")
                self.interrupt("needs_replan")
                return

    def _small_change(self, f: Frame, base: Frame | None = None) -> bool:
        return settle.small_change(f, base, self.cfg.replan_min_area)

    async def _settle(self) -> None:
        """Wait (bounded) until the screen shows a reaction to our last action."""
        if not self.cfg.dry_run and self._last_dispatch_t is not None:
            await settle.wait(self.ring, self.clock.now, self._last_dispatch_t, self._last_cmd,
                              self.cfg.app_response_timeout_s, lambda: self.killswitch.stopped or self.interrupted.is_set())

    def frontmost_app(self) -> str | None:
        """The frontmost app's name, when the client reports it (None: unknown)."""
        return None

    # -------------------------------------------------------------------- run
    async def run(self, task: str) -> RunResult:
        """Run a task. Held keys and buttons are released however it ends,
        including a cancel (user stop, session closed) or an unexpected error."""
        try:
            return await self._run(task)
        except BaseException:
            for w in self._watchers:
                w.cancel()
            self._watchers = []
            released = self.executor.release_all()
            if released:
                self.print(f"released held input: {' '.join(e.describe() for e in released)}")
            raise

    async def _run(self, task: str) -> RunResult:
        self.task = task
        start = self.clock.now()
        if self.tasks.active() is None:
            self.tasks.add(task, activate=True)
        first = await self.ring.wait_first(timeout=5.0)
        if first is None:
            return RunResult("error", error="no frames captured (Screen Recording permission?)")
        if self.transcript:
            await self.ground_target(self.transcript[-1], first)
        else:
            await self.ground_target(task, first)
        result = RunResult("max_turns")
        turn = 0
        while turn < self.cfg.max_turns:
            if self.killswitch.stopped:
                result.status = "stopped"
                result.summary = self.killswitch.reason or "stopped"
                break
            if self.clock.now() - start > self.cfg.max_seconds:
                result.status = "timeout"
                break
            if self.interrupted.is_set():
                released = self.executor.release_all()
                if released:
                    self.print(f"released held input: {' '.join(e.describe() for e in released)}")
                reasons = list(dict.fromkeys(self.reasons or [USER]))
                self.reasons = []
                if USER in reasons:
                    self.print("interrupted: waiting for the user to be idle for 1.5 s")
                    while self.user_idle and self.user_idle() < 1.5 and not self.killswitch.stopped:
                        await asyncio.sleep(0.1)
                self.interrupted.clear()
                # The real reason, as given; "needs_replan" wrote its own feedback.
                self.feedback += [USER_NOTE if r == USER else r for r in reasons if r != "needs_replan"]
            turn += 1
            early = None
            if (
                self._turn_mutated
                and self.cfg.early_done_threshold is not None
                and self.decider is not None
                and not self.cfg.dry_run
            ):
                # Overlap: the planner starts on the same frame while step_done
                # judges it; the planner's commands wait for the answer.
                self._hold = asyncio.Event()
                early = asyncio.create_task(self._early_done())
            self._turn_mutated = False
            self._showed = self._refused_turn = self._missing = False
            self._turn_verbs = []
            turn_task = asyncio.create_task(self._turn(turn))
            if early is not None:
                try:
                    p = await early
                except BaseException:
                    turn_task.cancel()
                    await asyncio.gather(turn_task, return_exceptions=True)
                    raise
                if p is not None and p >= self.cfg.early_done_threshold:
                    turn_task.cancel()
                    await asyncio.gather(turn_task, return_exceptions=True)
                    self._hold = None
                    self._log("early_done", turn=turn, p=p)
                    result.status, result.verified_p = "done", p
                    result.summary = f"verified complete by step_done (p={p:.2f}) without another planner turn"
                    turn -= 1  # that planner turn was abandoned before it acted
                    break
                self._hold.set()
                self._hold = None
            try:
                n, stopped = await turn_task
            except Exception as exc:
                result.status, result.error = "error", f"{type(exc).__name__}: {str(exc)[:300]}"
                break
            result.commands += n
            if stopped and self.killswitch.stopped:
                result.status, result.summary = "stopped", self.killswitch.reason or "stopped"
                break
            self._prose_turns = self._prose_turns + 1 if self._prose else 0
            if self._prose_turns >= 2:
                # Twice in a row it only talked: that is its answer. Say it and end.
                await self._say(turn, self._prose)
                result.status, result.summary = "asked", self._prose
                break
            if self.cfg.guide and self._showed and (self._done_summary is not None or not self._inspected):
                # Answered (or nothing more to look at): the user acts next.
                # Nothing changed on screen, so there is nothing to verify.
                # A turn whose lines were all refused gets another turn, with
                # the refusals as feedback.
                result.status = "done"
                result.summary = self._done_summary or " ".join(self.said[-2:]) or "answered"
                break
            if self._done_summary is None and self._asked():
                # The model needs the user (the prompt says: use say). Another
                # turn would only ask again on the same screen; the user
                # answers with a new request.
                result.status, result.summary = "asked", self.said[-1]
                self._log("asked", turn=turn, said=self.said[-1])
                break
            if self._done_summary is not None:
                summary = self._done_summary
                p = await self._verify_done(summary) if self.cfg.verify_done else None
                result.verified_p = p
                if self.cfg.verify_done and not self.cfg.dry_run and p is None:
                    # The action may have succeeded. A missing verdict is no reason to repeat it.
                    result.status, result.summary = "unverified", summary
                    result.error = "model said done but step_done returned no verdict"
                    break
                if p is not None and p < self.cfg.done_threshold:
                    if not self.cfg.dry_run and turn < self.cfg.max_turns:
                        self.print(f"not done yet: step_done p={p:.2f} < {self.cfg.done_threshold}, continuing")
                        self.feedback.append(
                            f"Verifier thinks the task is not done yet (p={p:.2f}). Check the screen and continue."
                        )
                        self._done_summary = None
                        continue
                    why = "dry-run: the screen never changes" if self.cfg.dry_run else "no turns left"
                    result.status = "unverified"
                    result.summary = summary
                    if self._refusal:
                        result.error = f"model said done but {self._refusal}"
                    else:
                        result.error = (
                            f"model said done but step_done p={p:.2f} < {self.cfg.done_threshold} "
                            f"(the latest screenshot does not show the claimed effect; {why})"
                        )
                    break
                result.status, result.summary = "done", summary
                break
            # Let the screen react before the next observation, and a page's list fill before Claude is asked.
            await self._settle()
            await self._page.ready(self.elements, self._ran, self._last_cmd, self.frontmost_app(), self._stopping,
                                    lambda: self.ring.last_changed_t)
        result.turns = turn
        # Clocks still waiting for a screen change are not worth waiting for.
        for w in self._watchers:
            w.cancel()
        await asyncio.gather(*self._watchers, return_exceptions=True)
        self._watchers = []
        released = self.executor.release_all()
        if released:
            self.print(f"released held input: {' '.join(e.describe() for e in released)}")
        result.timings = self.timings
        for t in self.timings:
            self._log("timing", **t.to_dict())
        self._log("run_done", status=result.status, summary=result.summary, turns=turn, commands=result.commands, error=result.error)
        return result


def timing_table(timings: list[ActionTiming]) -> str:
    cols = ["observation", "transport", "inference", "line", "dispatch", "app_response", "feedback", "total"]
    short = ["obs", "net", "inf", "line", "disp", "app", "fb", "total"]
    head = f"{'#':>5}  {'command':<34}" + "".join(f"{s:>7}" for s in short)
    rows = [head, "-" * len(head)]
    for t in timings:
        c = t.clocks()
        cells = "".join(f"{'-' if c[k] is None else f'{c[k]:.0f}':>7}" for k in cols)
        cmd = t.command if len(t.command) <= 34 else t.command[:31] + "..."
        rows.append(f"{t.turn}.{t.index:<3}  {cmd:<34}{cells}")
    return "\n".join(rows)
