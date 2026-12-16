"""One app, one task store and at most one acting turn at a time."""

import asyncio
import hmac
import json
import math
import os
import struct
import uuid
from contextlib import AsyncExitStack
from dataclasses import asdict
from io import BytesIO
from pathlib import Path

from PIL import Image

from .. import edit, instant, issues, overheard, quick
from ..brain import BrainConfig
from ..brain.app_hints import tips
from ..commands import PIXELS
from ..capture.ring import FrameRing
from ..clock import SessionClock
from ..decide import Question, get_decider
from ..providers import get_provider
from ..recipes import Recipes
from ..tasks import TaskStore
from ..elements import ElementStore
from ..issues_clean import shown_title
from ..types import Frame
from . import ears, handlers, keep, listen, problems, recent, selected
from .dispatch import DryRunOnly, SessionBrain, WireGate, WireSink, scripted
from .resume import Resume

HEADER = struct.Struct(">BdI")
MODES = {"dry-run", "background", "drive", "guide"}
LIVE_GONE = "Live mode is gone. Freefall now works with your Claude plan only; talk to it as usual."
GUIDE_HISTORY = 6  # earlier question/answer pairs a Guide follow-up sees


class NoModel:
    """The planner stand-in for instant commands: they never call a model."""

    name = "instant"
    coordinate_space = PIXELS
    timing = None

    def stream(self, *args, **kwargs):
        raise RuntimeError("instant commands never call a model")


class Session:
    def __init__(self, cfg, ws=None):
        self.ws = ws
        self.local = ws is None
        self.cfg = cfg
        self.id = "s_" + uuid.uuid4().hex
        self.clock = SessionClock()
        self.ring = FrameRing(cfg.ring_size)
        self.tasks = TaskStore()
        self.mode = "dry-run"
        self.modes = {"dry-run"}
        self.consent = False
        self.serial = 0
        self.pending = {}
        self.job = self.signoff = None  # signoff: the task that returns the capsule from "Not for me?" to Listening
        self.current, self.stopping = None, False
        self.asking = set()  # the ids of the questions put to him that wait for an answer
        self.stopped, self.sent = set(), {}  # sent: task id -> the row the app last got, so a task is told only when it changed
        self.state = {}
        self.held = set()
        self.status, self.detail = "Listening", None
        self.fresh_after = None
        self.capture = None
        self.display = 0
        self.target_app = None  # from session.create: the app the client aims input at, if any
        self.capture_mode = "screen"  # or "app" (Private mode: only target_app's windows, masked); the pointer lane needs "app"
        self.last_error = None
        self.capabilities = set()
        self.acted = []  # (t, verb, line) for every acknowledged mutating command
        self.media_seq = 0
        self.frame_guard = None  # optional per-frame privacy check (privacy.FrameGuard)
        self.ax_windows = []  # target window rects from the last ax.result, frame px
        self.ax_frame = None  # [w, h] of the frame those rects belong to
        self.elements = ElementStore()  # accessibility element tables (ax.elements)
        self.guide_history = []  # Guide mode: (question, what was said and shown), oldest first
        self.guard_refresh = None
        self.guard_stopped = False
        self.displays = {}  # display id -> session.create display info (origin, size in points)
        self.last_scroll = None  # (brain clock, dx, dy) of the last scroll that ran: "again"
        self.request_pointer = None  # {x, y} global points sent with the current request
        self.telemetry = None  # also set by the bench for planner runs
        self.look_until = 0.0  # other programs may look at the screen until this time (outside.py)
        self.menu, self.menu_app, self.front = [], None, None  # the front app's menu shortcuts, and its name (C4, C5)
        self.last_run, self.problem = [], None  # the lines the newest local run executed; why the newest task did not finish
        self.claude_ask = None  # listen.Request: the newest request Claude was given; None once the Mac ran something alone
        self.last_local = None  # listen.Request: what the Mac then ran alone, so "no, the other one" still has its words and steps
        self.front_hints = ()  # facts about the front app, picked by its name, bundle and window title (app_hints)
        self.recipes = Recipes(Path(cfg.data_dir) / "recipes.json")
        self.ears = ears.Ears(self)
        self.resume = Resume(self)  # a nudge pauses a task; "continue", "try again"
        self.recent = recent.Recent(self)  # the last three requests, for Claude (recent.py)
        self.posting = None  # the line that is on its way to the Mac
        if getattr(cfg, "log_sessions", False):
            from ..telemetry import Telemetry

            self.telemetry = Telemetry(cfg.runs_dir, self.clock, session_id=self.id, screen=self.ring.newest)

    async def emit(self, kind, **data):
        if self.ws is not None:
            await self.ws.send(
                json.dumps(
                    dict(
                        type=kind,
                        id="evt_" + uuid.uuid4().hex,
                        session=self.id,
                        ts=self.clock.now(),
                        data=data,
                    ),
                    allow_nan=False,
                )
            )

    async def emit_media(self, kind, payload):
        """Binary frame to the client (kind 3 = agent voice, PCM16 24 kHz)."""
        if self.ws is not None and payload:
            self.media_seq += 1
            await self.ws.send(HEADER.pack(kind, self.clock.now(), self.media_seq) + payload)

    async def label(self, value, detail=None):
        if value in ("Paused", "Listening"):
            self.held.clear()
        if (value, detail) != (self.status, self.detail):
            self.status, self.detail = value, detail
            await self.emit("computer.label.updated", label=value, **({"detail": detail} if detail else {}))

    async def request(self, key, kind, timeout, **data):
        future = self.pending[key] = asyncio.get_running_loop().create_future()
        self.asking |= {key} if kind == "confirm.request" else set()
        try:
            await self.emit(kind, **data)
            return await asyncio.wait_for(future, timeout)
        except TimeoutError:
            return None
        finally:
            self.pending.pop(key, None)
            self.asking.discard(key)

    def resolve(self, key, value):
        future = self.pending.get(key)
        if future and not future.done():
            future.set_result(value)

    def validate_mode(self, mode):
        if mode not in MODES or mode not in self.modes:
            raise ValueError("mode unavailable on this client")
        if mode == "drive" and not self.consent:
            raise ValueError("drive requires explicit app consent")

    def scripted_ok(self, mode):
        """May a scripted model (fake:) send input in `mode`? Dry-run and
        Guide always (Guide never sends input). Otherwise only background
        mode for a client that limits capture and input to one declared app
        (`target_app`, e.g. FixtureApp in tests and benches): events then go
        to that app's pid and nowhere else."""
        return mode in ("dry-run", "guide") or (mode == "background" and bool(self.target_app) and not self.local)

    def proof(self, data):
        """C12: HMAC-SHA256 of the client's nonce under the app's token, for a brain the app started."""
        token, nonce = os.environ.get("FREEFALL_APP_TOKEN"), data.get("nonce")
        if nonce is not None and not (isinstance(nonce, str) and 0 < len(nonce) <= 128):
            raise ValueError("invalid nonce")
        if not token or nonce is None:
            return {}
        return {"proof": hmac.new(token.encode(), nonce.encode(), "sha256").hexdigest()}

    def set_displays(self, displays):
        """The client's display list (session.create, or client.state when it moves to another display)."""
        if not isinstance(displays, list):
            raise ValueError("invalid session capabilities")
        if displays and (type(displays[0]["id"]) is not int or not 0 <= displays[0]["id"] <= 0xFFFFFFFF):
            raise ValueError("invalid display")
        if displays:
            self.display = displays[0]["id"]
        self.displays = {d["id"]: d for d in displays if isinstance(d, dict) and type(d.get("id")) is int}

    async def create(self, data):
        proof = self.proof(data)
        modes = data.get("modes", [])
        if not isinstance(modes, list):
            raise ValueError("invalid session capabilities")
        self.set_displays(data.get("displays", []))
        self.modes = MODES.intersection(modes) | {"dry-run"}
        self.consent = data.get("drive_consent") is True
        self.mode = data.get("mode", "dry-run")
        self.validate_mode(self.mode)
        self.capabilities = {c for c in data.get("capabilities", []) if isinstance(c, str)}
        target = data.get("target_app")
        if target is not None and not (isinstance(target, str) and len(target) <= 256 and target.isprintable()):
            raise ValueError("invalid target_app")
        self.target_app = target if isinstance(target, str) and target.strip() else None
        capture = data.get("capture")
        if capture is not None and capture not in ("screen", "app"):
            raise ValueError("invalid capture")
        # Clients from before capture modes limited capture to the target app.
        # ("app" without a target app: the client captures nothing.)
        self.capture_mode = capture or ("app" if self.target_app else "screen")
        await self.emit(
            "session.created",
            session=self.id,
            brain="freefall/0.2",
            provider=self.cfg.provider,
            decider=self.cfg.decider,
            password_apps=list(selected.PASSWORD_APPS),
            **proof,
        )
        await self.emit("computer.label.updated", label=self.status)
        listen.warm(self.cfg)

    def media(self, msg):
        kind, ts, seq = HEADER.unpack_from(msg)
        if not math.isfinite(ts) or ts < 0:
            raise ValueError('invalid timestamp')
        payload = msg[HEADER.size :]
        if kind == 2:  # sound is never kept or sent anywhere: the Mac hears him and sends words
            return
        if kind != 1 or (self.ring.newest() and seq <= self.ring.seq):
            raise ValueError("invalid frame kind or sequence")
        try:
            image = Image.open(BytesIO(payload), formats=["JPEG"])
        except Image.DecompressionBombError as exc:
            raise ValueError("frame too large") from exc
        with image as im:  # the header is enough: a picture is decoded where it is used
            if im.width * im.height > 16000000:
                raise ValueError("frame too large")
            w, h = im.size
        if self.frame_guard is not None and not self.frame_guard(payload):
            # Dropped before the ring, so no model ever sees it. A tripped
            # guard ends any task at once; a frame of a new size
            # (the capture region changed) needs fresh window rects.
            g = self.frame_guard
            work = None
            if g.tripped and not self.guard_stopped:
                self.guard_stopped = True
                work = self.stop_for_guard()
            elif not g.tripped and g.unknown and (self.guard_refresh is None or self.guard_refresh.done()):
                work = self.refresh_guard()
            if work is not None:
                try:
                    self.guard_refresh = asyncio.get_running_loop().create_task(work)
                except RuntimeError:
                    work.close()  # no event loop (unit tests)
            return
        prev = self.ring.newest()
        self.ring.push(
            Frame(
                payload,
                w,
                h,
                self.clock.now(),
                changed=not prev or prev.jpeg != payload,
                meta={"client_ts": ts, "display": self.display},
            ),
            seq=seq,
        )

    def guard_tripped(self):
        return self.frame_guard is not None and bool(self.frame_guard.tripped)

    async def receive(self, msg):
        if isinstance(msg, bytes):
            self.media(msg)
            return
        event = json.loads(msg)
        d = event["data"]
        if not isinstance(d, dict):
            raise ValueError("invalid event data")
        kind = event["type"]
        handler = handlers.HANDLERS.get(kind) if isinstance(kind, str) else None
        if handler is None and isinstance(kind, str) and kind.startswith("live."):
            await self.emit("error", code="live_removed", message=LIVE_GONE)
            return
        if handler is None:
            raise ValueError("unknown event")
        await handler(self, d, kind)

    def describe(self, t):
        if t is None:
            raise ValueError("unknown task")
        return dict(task_id=t.id, title=shown_title(t.title), state="stopped" if t.id in self.stopped else t.status, notes=self.tasks.notes(t.id))  # the app keeps a history file: no secret in a title

    async def publish_tasks(self):
        for t in self.tasks.list():
            if self.sent.get(t.id) != (row := self.describe(t)):
                await self.emit("task.updated", **row)
                self.sent[t.id] = row

    @property
    def private_capture(self):
        """Frames show only the target app's windows (Private mode)."""
        return bool(self.target_app) and self.capture_mode == "app" and not self.local

    def pointer(self):
        """The pointer lane, only for a remote client capturing one target app
        (Private mode). Screen capture and local sessions never get one.
        """
        if not self.cfg.pointer or not self.private_capture:
            return None
        from ..point import get_pointer

        return get_pointer(self.cfg.pointer, self.cfg)

    def brain(self, provider=None, decider=None, planning=False, model=None, first=None, guide=False):
        """planning=True: the provider writes the lines (a task), not the owner (`act`). model: a provider object
        to use instead of building one (instant commands). first: an early answer (early.Started) this brain's
        first turn uses as it is. guide: this request only shows, as in Guide mode, whatever the mode."""
        cfg = self.cfg
        if model is None:
            decision = get_decider(decider or cfg.decider, cfg)
        else:
            try:
                decision = get_decider(decider or cfg.decider, cfg)
            except Exception:
                decision = None  # no key yet: the gate's offline checker answers
        guide = guide or self.mode == "guide"
        sink = WireSink(self, scripted=planning and scripted(provider or cfg.provider), guide=guide)
        sink.held.keys = list(self.state.get("held", []))
        b = SessionBrain(
            provider=model or get_provider(provider or cfg.provider, cfg),
            decider=decision,
            ring=self.ring,
            executor=sink,
            clock=self.clock,
            tasks=self.tasks,
            gate=WireGate(self, decision),
            printer=lambda _: None,
            pointer=None if guide else self.pointer(),  # the pointer lane clicks: never in Guide
            elements=None if self.local else self.elements,
            menu=lambda: self.menu if self.menu_app == self.front else (),
            telemetry=self.telemetry,
            config=BrainConfig(
                dry_run=self.mode == "dry-run",
                max_turns=cfg.max_turns,
                max_seconds=cfg.max_seconds,
                max_tokens=cfg.max_tokens,
                frames_per_turn=cfg.frames_per_turn,
                app_response_timeout_s=cfg.app_response_timeout_s,
                coordinate_space=cfg.coordinate_space,
                guide=guide,
                background=self.mode == "background",
            ),
        )
        b.cursor_in = self.pointer_px  # the stream draws no pointer: Claude reads it as text
        b.tips = lambda: tips(self.front, self.front_hints)
        if state_hint := {k: v for k, v in self.state.items() if k != "drive_consent"}:
            b.hints.append("Client state (untrusted): " + json.dumps(state_hint)[:1024])
        if guide and self.guide_history:
            b.hints.append("Earlier in this conversation (oldest first):\n" + "\n".join(
                f"- User asked: {q!r}; you answered: {a}" for q, a in self.guide_history[-GUIDE_HISTORY:]
            ))
        if first is not None:
            listen.take_over(b, first)
        return b

    def idle(self):
        if self.stopping or self.job and not self.job.done():
            raise ValueError("busy, stop the active task first")

    async def asked(self, d):
        """What his words asked of the Mac's selection or clipboard (selected.py); he is told when it was not read."""
        pieces = selected.take(d, self.front)
        if selected.refused(pieces):
            await self.emit("say", text=selected.REFUSAL)
        return pieces

    async def start(self, text, mode=None, provider=None, decider=None, key=None, *, first=None, ran=(), asked=()):
        self.idle()
        if not text.strip():
            raise ValueError("empty task")
        self.validate_mode(mode or self.mode)
        # Instant commands ("scroll down", "next tab") run without a model; a task from the list or a named provider is always planned.
        if key is None and provider is None and first is None and not ran and not asked:
            if (took := await self.resume.hear(text)) is not None:  # "continue", "try again"
                return took
            intent = instant.match(text, last_scroll=self.last_scroll, now=self.clock.now(), app=self.front, menu=self.menu if self.menu_app == self.front else (), listed=quick.names(self.elements.latest)) or edit.fix(text, self.acted, self.clock.now())
            if intent is not None:
                return self.start_instant(text, intent, mode, decider)
        # A scripted planner (fake:demo) replays fixed clicks without looking at the screen: never let it reach a real app.
        if scripted(provider or self.cfg.provider) and not self.scripted_ok(mode or self.mode):
            raise DryRunOnly()
        previous = self.mode
        self.mode = mode or self.mode
        try:
            b = self.brain(provider, decider, planning=True, first=first, guide=listen.show_only(text))
        except Exception:
            self.mode = previous
            raise
        b.hints.extend(self.recent.hint())
        if ran:
            b.hints.append(self.resume.told(ran) or listen.told(ran))
        if asked:  # the first turn only; not in the task, the log or the recipes
            b.provider = selected.Quoted(b.provider, asked)
        t = self.tasks.activate(key) if key else self.tasks.add(text, activate=True)
        self.resume.begin(b, t, ran)
        self.telemetry and self.telemetry.event("task_start", task_id=t.id, mode=self.mode)
        self.stopped.discard(t.id)
        self.current = t.id
        self.claude_ask = listen.Request(text, tuple(ran), b, self.clock.now())
        self.job = asyncio.create_task(self.plan(b, t, ran, bool(asked)))
        return self.describe(t)

    async def fresh(self):
        if self.fresh_after is not None:
            if not await self.ring.wait_for(lambda f: f.t > self.fresh_after, 5):
                raise instant.InstantError("No new picture of the screen arrived. Try again.")
            self.fresh_after = None

    async def plan(self, b, t, ran=(), asked=False):
        await self._job(t, self.run_plan(b, t, ran, asked))

    async def run_plan(self, b, t, ran, asked=False):
        await self.label("Thinking")
        await self.publish_tasks()
        await self.fresh()
        result = await b.run(t.title)
        if self.claude_ask is not None and self.claude_ask.brain is b:
            self.claude_ask.ended, self.claude_ask.status = self.clock.now(), result.status
        if b.cfg.guide:
            shown = "; ".join(b.confirmed)
            self.guide_history.append((t.title[:300], shown[:600] or "(nothing)"))
            del self.guide_history[:-GUIDE_HISTORY]
        if overheard.settle(self, b, t, ran, result):  # done "not for me": nothing said, kept or joined
            return None
        self.recent.add(t.title, b, result.status, asked)
        if result.status == "done" and not asked:
            listen.remember(self, t.title, ran, b)
        # "asked": the model put a question to the user (spoken as a say
        # line); the user answers with a new request. Not a failure.
        if result.status not in ("done", "asked"):
            return problems.not_done(result, problems.step_failure(b), t.title)
        return None

    async def _job(self, t, work, quiet=False):
        """The end of every task, instant or planned: one plain sentence says why it did not finish.
        `quiet`: a step run on words he has not finished says nothing when it fails."""
        try:
            async with asyncio.timeout(self.cfg.max_seconds):
                problem = await work
        except Exception as exc:
            problem = problems.explain(exc, t.title)
            self.tasks.note(problem.words, t.id)
            self.telemetry and self.telemetry.event("task_failed", **issues.crash(exc))  # the real error, not only the words he hears
        self.resume.ended(t.id, problem)
        if problem:
            self.stopped.add(t.id)
            if not quiet and problem.code != "missing":
                await self.emit("error", code=problem.code, message=problem.words)
        self.tasks.done(t.id)
        self.current, self.problem = None, problem
        await self.publish_tasks()
        await self.label("Listening")
        return problem is None

    # ------------------------------------------------------- instant commands
    def start_instant(self, text, intent, mode=None, decider=None):
        """Run an instant command as a task of its own (src/freefall/instant.py)."""
        self.mode = mode or self.mode
        t = self.tasks.add(text, activate=True)
        self.telemetry and self.telemetry.event("task_start", task_id=t.id, mode=self.mode, instant=intent.kind)
        self.stopped.discard(t.id)
        self.current, self.claude_ask, self.last_local = t.id, None, None
        self.job = asyncio.create_task(listen.instant_job(self, t, intent, decider))
        return self.describe(t)

    def pointer_px(self, frame):
        """The pointer sent with this request (push to talk), in `frame`
        pixels, or None: typed text carries none, so its scrolls land at the
        frame centre and a typed "click" asks the user to point and say it."""
        p = self.request_pointer
        return instant.pointer_in_frame(p["x"], p["y"], frame, self.displays) if p else None

    async def run_instant(self, t, intent, decider=None):
        await self.fresh()
        frame = self.ring.newest() or await self.ring.wait_first()
        if frame is None:
            raise instant.InstantError("No screen frame yet: Freefall needs Screen Recording to act.")
        return await keep.work(self, t, instant.plan(intent, frame.width, frame.height, self.pointer_px(frame)), decider)

    async def run_local(self, text, lines, table=None, quiet=False):
        """Run command lines found on the Mac, no model, as a task of their own. True when every line ran."""
        self.idle()
        t = self.tasks.add(text, activate=True)
        self.telemetry and self.telemetry.event("task_start", task_id=t.id, mode=self.mode, instant=listen.kind_of(lines))  # a failed step carries no earlier request
        self.stopped.discard(t.id)
        self.current, self.last_run, self.claude_ask, self.last_local = t.id, [], None, None
        self.job = asyncio.create_task(self._job(t, keep.work(self, t, lines, None, table), quiet))
        try:
            ok = await self.job
            self.last_local = listen.Request(text, tuple(self.last_run), None, self.clock.now(), self.clock.now(), "done" if ok else "failed")
            return ok
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise
            return False

    async def run_lines(self, t, lines, decider=None, table=None, end_ok=False):
        """The lines go through the same safety gate, mode checks and client acknowledgements as a
        model's lines. Returns the sentence that says why they did not all run, or None."""
        await self.fresh()
        b = self.brain(decider=decider, model=NoModel())
        if table is not None:  # `#N` in these lines means what it meant in this table
            b.elements = ElementStore()
            b.elements.put(table)
        await self.publish_tasks()
        await b.raw(lines)
        self.last_run = listen.ran_by(b)
        self.tasks.note("instant: " + "; ".join(b.confirmed), t.id)
        why = problems.step_failure(b) or ("stopped" if len(b.timings) < len(lines) else None)
        return listen.unrun(t.title, why, lines[len(self.last_run):], end_ok and keep.at_end(b, why))

    async def ax_query(self):
        """Actionable elements of the session's target app (only that app when
        one is set; the frontmost app only without a target), in frame px."""
        key = "ax_" + uuid.uuid4().hex
        reply = await self.request(key, "ax.query", 2.0, query_id=key)
        if not reply:
            return None
        wins = reply.get("windows")
        self.ax_windows = [r for r in wins if isinstance(r, list)] if isinstance(wins, list) else []
        self.ax_frame = reply.get("frame")
        if self.frame_guard is not None:
            self.frame_guard.learn(self.ax_frame, self.ax_windows)
        return [e for e in reply.get("elements", []) if isinstance(e, dict)]

    async def refresh_guard(self):
        """Fetch window rects for the client's newest frame size; the guard
        keeps dropping frames until they arrive."""
        try:
            await self.ax_query()
        except Exception as exc:
            self.last_error = f"guard refresh: {type(exc).__name__}: {exc}"[:300]

    async def stop_for_guard(self):
        """The frame guard tripped: end any running task now, so no further model call happens."""
        self.last_error = f"frame guard tripped: {self.frame_guard.tripped}"
        await self.stop(False)

    async def stop(self, notify=True, *, replace=False):
        """`replace`: a new request takes over, so the words he is saying and the screen stay as they are."""
        self.resume.cut_short(self.current, replace)
        job = self.job if self.job != asyncio.current_task() else None
        if job:
            job.cancel()  # first, before any await: a stop cut short still ends the task, and its countdown
        self.stopping = True
        try:  # cut short, a stop must not leave every later request "busy"
            if not replace:
                self.recent.clear()
                self.look_until = 0.0
                await self.ears.drop()
                self.fresh_after = self.clock.now()
            if job:
                await asyncio.gather(job, return_exceptions=True)
            if self.current:
                self.stopped.add(self.current)
                self.tasks.done(self.current)
                self.current = None
        finally:
            self.stopping = False
        if notify:
            await self.label("Paused")
            await self.publish_tasks()

    async def close(self):
        async with AsyncExitStack() as cleanup:
            if self.telemetry:
                cleanup.callback(self.telemetry.close)
            cleanup.callback(self.tasks.close)
            if self.capture:
                cleanup.callback(self.capture.stop)
            await self.stop(False)

    async def call(self, op, **args):
        if self.local and op == "run_task":
            self.validate_mode(args.get("mode") or self.mode)
        if (
            self.local
            and op in ("observe", "run_task", "act", "decide")
            and not self.capture
        ):
            from ..capture.backends import make_backend
            from ..capture.capturer import Capturer
            from ..capture.displays import pick_display
            from ..capture.gate import ChangeGate

            self.capture = Capturer(
                make_backend("auto", self.cfg.exclude_bundle_ids),
                pick_display(self.cfg.display),
                self.clock,
                self.ring,
                fps=self.cfg.fps,
                max_edge=self.cfg.max_edge,
                jpeg_quality=self.cfg.jpeg_quality,
                gate=ChangeGate(self.cfg.change_threshold, self.cfg.heartbeat_s),
            ).start()
        if self.local and op in ("act", "decide") and not await self.ring.wait_first():
            raise ValueError("no screen frame")
        match op:
            case "observe":
                if not await self.ring.wait_first():
                    raise ValueError("no screen frame")
                f = self.ring.newest()
                return dict(
                    jpeg=f.b64(),
                    seq=f.seq,
                    label=self.status,
                    mode=self.mode,
                    tasks=await self.call("tasks"),
                )
            case "tasks":
                return [self.describe(t) for t in self.tasks.list()]
            case "task_status":
                return self.describe(self.tasks.get(args["id"]))
            case "set_mode":
                self.idle()
                self.validate_mode(args["mode"])
                self.mode = args["mode"]
                return dict(mode=self.mode)
            case "stop":
                await self.stop()
                return dict(stopped=True)
            case "run_task":
                return await self.start(**args)
            case "act":
                self.idle()
                self.validate_mode(self.mode)

                async def act():
                    await self.fresh()
                    return await self.brain().raw(args["lines"])

                self.job = asyncio.create_task(act())
                try:
                    return await self.job
                except asyncio.CancelledError:
                    if asyncio.current_task().cancelling():
                        raise
                    raise ValueError("interrupted")
                finally:
                    await self.label("Listening")
            case "decide":
                answers = await get_decider(self.cfg.decider, self.cfg).decide(
                    [Question(**q) for q in args["questions"]],
                    images=self.ring.latest(),
                )
                return [asdict(a) for a in answers]
            case _:
                raise ValueError("unknown operation")
