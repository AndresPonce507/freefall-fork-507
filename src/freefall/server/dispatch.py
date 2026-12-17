"""Per-run bridge from the streaming planner to an acknowledging client."""

import contextlib
import uuid
from io import BytesIO

from PIL import Image
from ..act.quartz import DryRunBackend
from ..act.executor import Executor, ExecResult
from ..brain.loop import Brain
from ..clock import ActionTiming
from ..commands import (
    COORD_VERBS,
    ELEMENT_REF_VERBS,
    GUIDE_VERBS,
    MUTATING,
    Command,
    describe_command,
    element_name,
    element_text,
    parse_line,
    quote,
)
from ..elements import TEXT_ROLES
from ..issues_clean import scrub
from ..safety.gate import SafetyGate
from ..safety.words import AUTO, words_of
from .outside import by_other


def target(cmd, frame):
    if cmd.verb in ELEMENT_REF_VERBS:
        el = cmd.args["element"]
        return dict(x=el["x"] + el["w"] // 2, y=el["y"] + el["h"] // 2, display=frame.meta.get("display", 0))
    if cmd.verb not in COORD_VERBS:
        return None
    a = cmd.args
    return dict(
        x=a.get("x", a.get("x1")),
        y=a.get("y", a.get("y1")),
        display=frame.meta.get("display", 0),
    )


def _changes(f):
    """The `[x, y, w, h]` boxes a frame says changed, [] when none, None when it does not say."""
    rects = f.meta.get("changed_rects") or None  # [] beside a changed_rect is not "unchanged"
    if rects is None:
        rects = f.meta.get("changed_rect")
        rects = None if rects is None else [] if rects == [] else [rects]
    return rects if isinstance(rects, list) else None


def _touches(rects, box):
    for r in rects:
        if not (isinstance(r, list) and len(r) == 4 and all(type(v) is int for v in r)):
            return True  # unreadable: assume it reaches the click
        x, y, w, h = r
        if x < box[2] and x + w > box[0] and y < box[3] and y + h > box[1]:
            return True
    return False


def _cleared(frame, latest, later, box):
    """True when every frame after `frame` up to `latest` is present and says its change misses `box`."""
    later = later or [latest]
    if [f.seq for f in later] != list(range(frame.seq + 1, latest.seq + 1)):
        return False
    return all(r is not None and not _touches(r, box) for r in map(_changes, later))


def _middle(cmd, frame):
    """A scroll aimed at the middle third of the window moves whatever page is there: a picture that changed does not make it wrong."""
    a = cmd.args
    return cmd.verb == "scroll" and frame.width / 3 <= a["x"] <= frame.width * 2 / 3 and frame.height / 3 <= a["y"] <= frame.height * 2 / 3


def stale(cmd, frame, latest, later=None):
    """`later`: every frame after `frame` up to `latest`; their changed boxes can clear the click without decoding pictures."""
    if cmd.verb in ELEMENT_REF_VERBS:
        return False  # the client re-reads the element itself before acting
    point = target(cmd, frame)
    if not point or latest is frame:
        return False
    if (frame.width, frame.height, frame.meta.get("display")) != (
        latest.width,
        latest.height,
        latest.meta.get("display"),
    ):
        return True
    if frame.jpeg == latest.jpeg or _middle(cmd, frame):
        return False
    x, y = point["x"], point["y"]
    u, v = cmd.args.get("x2", x), cmd.args.get("y2", y)
    box = (min(x, u) - 8, min(y, v) - 8, max(x, u) + 9, max(y, v) + 9)
    if _cleared(frame, latest, later, box):
        return False

    def pixels(f):
        with Image.open(BytesIO(f.jpeg)) as im:
            return im.crop(box).tobytes()

    return pixels(frame) != pixels(latest)


ASK_S = 60  # a waiting question
AUTO_S = 4  # a countdown he can stop
AUTO_SLACK_S = 6  # the app gives up after 9 s in all (BuddyModel.runCountdown); this wait must outlast it
ASKED = AUTO | {"reply", "respond", "responder", "responde"}  # what a request of his says when it asks for a send or a delete
NO_ANSWER = "I didn't do it, because you didn't answer."
NOT_SHOWN = "I didn't do it, because the countdown never finished on your screen."
CLICK_YES = "Click Yes on the screen."
CARD_CHARS = 60
counting: set[str] = set()  # the questions that are countdowns: they have no Yes to click


def question(cmd, app) -> str:
    """What the card asks in plain words: the button named, in which app."""
    what = element_text(cmd) if cmd.verb == "el_press" else ""
    return (f"Press the {what}" if what else describe_command(cmd)) + (f" in {app[:40]}" if app else "")


def card_detail(table) -> str:
    """Card only, never spoken or kept: who it goes to (a To field, else the window's title) and the first words of what he wrote."""
    if table is None:
        return ""
    els = table.elements.values()
    to = next((e["value"] for e in els if e.get("value") and element_name(e).strip(" :").lower() == "to"), table.title)
    draft = next((e["value"] for e in els if e.get("focused") and e["role"] in TEXT_ROLES and e.get("value")), "")
    return " · ".join(x for x in (" ".join(to.split())[:CARD_CHARS], f'"{" ".join(draft.split())[:CARD_CHARS]}"' if draft else "") if x)


def step_of(cmd):
    """The verb of a step and the words it would type (None for any step that types nothing)."""
    named = cmd.args.get("named")
    verb, text = (named.verb, named.text) if named else (cmd.verb, cmd.args.get("text"))
    return verb, (text or "" if verb in ("type", "el_type") else None)


class WireGate(SafetyGate):
    def __init__(self, session, decider):
        self.s = session
        cfg = session.cfg
        live = session.mode != "dry-run"
        super().__init__(
            decider,
            live=live,
            confirm=self.ask,
            threshold=cfg.risk_threshold,
            timeout_s=cfg.risk_timeout_s,
            mode=cfg.risk_check,
        )

        self.held = session.held

    async def ask(self, cmd, verdict):
        s = self.s
        key = uuid.uuid4().hex
        auto = verdict.auto and self.asked_for()
        await s.label("Waiting for you")
        extra = {"auto": True} if auto else {}
        if detail := card_detail(s.elements.latest):
            extra["detail"] = detail
        counting.update({key} if auto else ())
        asked_t = s.clock.now()
        try:
            approved = await s.request(
                key,
                "confirm.request",
                AUTO_S + AUTO_SLACK_S if auto else ASK_S,
                confirm_id=key,
                cmd_id=s.cmd_id,
                summary=question(cmd, None if auto else s.front) + (" (held: " + ", ".join(sorted(self.held)) + ")" if self.held else ""),
                countdown_s=AUTO_S if auto else ASK_S,
                **extra,
            )
        finally:
            counting.discard(key)
        if approved is False:  # his No, or a key of his that ended it: not a problem, but the run record says it happened
            self.said_no(cmd, verdict.reason, s.clock.now() - asked_t)
        if approved == "not_shown":  # his screen could not show it: a no that is ours to fix, so it is listed
            self.tell("not_shown", cmd, verdict.reason)
        if approved is None:
            self.tell("no_answer", cmd, verdict.reason)
            await s.emit("say", text=NOT_SHOWN if auto else NO_ANSWER)
        await s.label("Working", step_detail(cmd))
        return approved is True

    def asked_for(self):
        """A countdown is only for a send or delete his own words name; a page's Send, or a task another program started, waits for his Yes."""
        s = self.s
        task = s.tasks.get(s.current)
        return task is not None and s.current not in by_other.get(s, ()) and bool(words_of([task.title]) & ASKED)

    def tell(self, kind, cmd, reason):
        """One event for the list of what failed (issues.py); it never changes what the request does."""
        typed = step_of(cmd)[1]  # what it would type; None for any other step
        if (log := self.s.telemetry) is None:
            return
        with contextlib.suppress(Exception):  # the step is named (never its typed text) so the entry says what was refused
            log.event("refusal", kind=kind, reason=scrub(f"{describe_command(cmd)}: {reason or 'no reason given'}", typed or ""),
                      typing=typed is not None)

    def said_no(self, cmd, reason, stood):
        """One event: the step's verb, the guard's reason and how long the question stood; never the words it would type."""
        verb, typed = step_of(cmd)
        if (log := self.s.telemetry) is not None:
            with contextlib.suppress(Exception):
                log.event("answered_no", verb=verb, reason=scrub(reason or "no reason given", typed or ""), stood_s=round(stood, 2))

    async def finalize(self, cmd, v):
        s = self.s
        await s.emit(
            "computer.safety.finished",
            cmd_id=s.cmd_id,
            outcome="block" if v.action == "deny" else v.action,
            risk=v.risk,
            reason=v.reason,
        )
        v = await super().finalize(cmd, v)
        if v.action == "deny" and not v.reason.endswith("(not confirmed)"):
            self.tell("refused", cmd, v.reason)
        return v


class DryRunOnly(ValueError):
    """A scripted (fake:) planner asked to act outside dry-run."""

    MESSAGE = ("The Demo model is scripted and runs in dry-run only. "
               "Switch to Dry-run, or pick a real model for Background or Drive.")

    def __init__(self, message: str = MESSAGE):
        super().__init__(message)


SCRIPTED_VENDORS = {"fake"}
MAX_ANSWER = 2000  # the most of a client's answer the brain reads
RETRIES = 2  # failed steps in a row Claude may work around before the task ends
REFUSED = ("dry_run_only", "mode_unavailable", "guide_mode")  # retrying would only be refused again


def looked(cmd, seen: dict) -> dict[str, str]:
    """What the app saw of the page a scroll acted on, short: its verdict goes in the step's record, and the problem list believes it."""
    return {k: str(seen[k])[:80] for k in ("moved", "reply") if k in seen} if cmd.verb == "scroll" else {}


def field_of(cmd, seen: dict) -> dict[str, str] | None:
    """The field a `type` went into, as the client saw it: its names and whether it then held the text (yes, no, unknown), never the text."""
    return {k: str(seen[k])[:80] for k in ("role", "title", "label", "id", "exact") if k in seen} if cmd.verb in ("type", "el_type") else None


DOING = {"press": "Pressing", "el_press": "Pressing", "click": "Clicking", "type": "Typing", "el_type": "Typing in", "el_focus": "Going to",
         "scroll": "Scrolling", "open": "Opening", "menu": "Choosing", "find": "Finding", "select": "Selecting", "drag": "Dragging",
         "readback": "Reading it back"}


def step_detail(cmd) -> str:
    """What the capsule says a step does, in plain words, and the element it aims at; never the text of a type. Other steps show nothing."""
    name = cmd.args.get("name")
    return f"{DOING[cmd.verb]} {element_text(cmd) or (quote(name) if name else '')}".strip() if cmd.verb in DOING else ""


def scripted(spec: str | None) -> bool:
    """True for providers that replay a fixed script instead of looking at the screen."""
    return (spec or "").partition(":")[0].strip().lower() in SCRIPTED_VENDORS


class WireSink(Executor):
    guide = False  # this one request only shows (point, circle), whatever the session's mode

    def __init__(self, session, scripted=False, guide=False):
        super().__init__(DryRunBackend(), session.clock)
        self.s = session
        # Set when a scripted planner drives this sink: its lines never leave dry-run.
        self.scripted = scripted
        self.observed: dict[str, str] = {}  # what the client saw of the step it just ran: moved, reply
        self.guide = guide

    async def execute(self, cmd, frame):
        s = self.s
        if cmd.verb == "named":
            return ExecResult(cmd, error="unbound name")
        if self.scripted and not s.scripted_ok(s.mode):
            return ExecResult(cmd, error="dry_run_only")
        if (s.mode == "guide" or self.guide) and cmd.verb not in GUIDE_VERBS:
            # The brain refuses these first; this holds even if a caller skips it.
            return ExecResult(cmd, error="guide_mode: Guide never acts")
        if cmd.verb == "say":
            await s.emit("say", text=cmd.args["text"])
        if cmd.verb in ("task", "note"):
            await s.publish_tasks()
        if s.local:
            res = await super().execute(cmd, frame)
            if cmd.verb == "scroll" and res.error is None:
                s.last_scroll = (s.clock.now(), cmd.args["dx"], cmd.args["dy"])
            return res
        s.validate_mode(s.mode)
        newest = s.ring.newest()
        if stale(cmd, frame, newest, [f for f in s.ring.latest(s.cfg.ring_size) if f.seq > frame.seq]):
            return ExecResult(cmd, error="stale_target")
        if cmd.verb == "inspect":
            await s.emit(
                "ink.draw", shape="rect", params=cmd.args, color="#4285ff", ttl_ms=1200
            )
        item = dict(
            cmd_id=s.cmd_id,
            line=cmd.raw,
            seq=frame.seq,
            frame_seq=frame.seq,
            mode=s.mode,
        )
        if point := target(cmd, frame):
            item["target"] = point
        if cmd.verb in ELEMENT_REF_VERBS:
            if cmd.args.get("table") is None:
                return ExecResult(cmd, error="no element table")
            # The client resolves #N in this table and re-reads the element.
            item["element"] = dict(table=cmd.args["table"], n=cmd.args["el"])
        await s.label("Working", step_detail(cmd))
        s.posting, before = cmd.raw, s.last_scroll
        if cmd.verb == "scroll":  # "again" / "a little more" repeat it (instant.py), also when he says them while it still moves
            s.last_scroll = (s.clock.now(), cmd.args["dx"], cmd.args["dy"])
        try:
            reply = await s.request(s.cmd_id, "computer.commands", 30, cmds=[item])
        finally:
            s.posting = None
        if not reply or reply.get("ok") is not True:
            s.last_scroll = before
            return ExecResult(
                cmd, error=(reply or {}).get("error") or "no acknowledgement"
            )
        if cmd.verb in MUTATING:
            s.acted.append((s.clock.now(), cmd.verb, cmd.raw))
        seen = reply.get("observed") or {}
        self.observed = looked(cmd, seen)
        answer = seen.get("reply") if cmd.verb in ("file_find", "scroll") else None
        return ExecResult(cmd, posted_t=s.clock.now(), answer=answer[:MAX_ANSWER] if isinstance(answer, str) else None, typed_into=field_of(cmd, seen))


class SessionBrain(Brain):
    failed_in_row = 0

    def frontmost_app(self):
        """The client's last report (client.state); None in Private mode when
        another app is in front, or before the first report."""
        name = self.executor.s.state.get("frontmost_app")
        return name if isinstance(name, str) else None

    async def _dispatch(self, cmd, timing, frame, assessment=None):
        if cmd.verb == "point" or self.refuses(cmd):
            # Not sent to the client: pointer lines come back through this method
            # (cmd id, gate, client ack).
            # Guide mode refuses acting lines before they get a command id.
            return await Brain._dispatch(self, cmd, timing, frame, assessment)
        s = self.executor.s
        if self.interrupted.is_set() or self.killswitch.stopped:
            if assessment:
                assessment.cancel()
            return
        if not s.local:
            self.executor.held.keys = list(s.state.get("held", []))
        s.serial += 1
        s.cmd_id = f"c_{s.serial:012d}"
        await s.emit("computer.safety.started", cmd_id=s.cmd_id)
        self.executor.observed = {}
        await super()._dispatch(cmd, timing, frame, assessment)
        timing.extra |= {"cmd_id": s.cmd_id, **self.executor.observed}
        await self.report(timing)
        error = timing.extra.get("error")
        if error or timing.extra.get("verdict") == "deny":
            self._done_summary = None
            await self._failed(cmd, error, frame)
        elif cmd.verb in MUTATING:
            self.failed_in_row = 0

    async def _failed(self, cmd, error, frame):
        if not error or error.startswith(REFUSED):
            self.killswitch.trigger("command failed or denied")
            return
        self.failed_in_row += 1
        if self.failed_in_row > RETRIES:
            self.killswitch.trigger(f"{self.failed_in_row} steps failed in a row, the last: {error}")
            return
        stale = error == "stale_target"
        self.feedback = [f for f in self.feedback if not f.endswith(f" failed: {error}")]  # told once, below
        self.interrupt("The screen changed before that click; it did not run." if stale
                       else f"{cmd.as_written} failed ({error}); the rest of that turn did not run.")
        if stale and not await self.executor.s.ring.wait_for(lambda f: f.seq > frame.seq, 5):
            self.killswitch.trigger("no fresh frame")

    async def report(self, timing):
        c = timing.clocks()
        await self.executor.s.emit(
            "clock.report",
            cmd_id=timing.extra["cmd_id"],
            obs=c["observation"],
            net=c["transport"],
            inf=c["inference"],
            line=c["line"],
            disp=c["dispatch"],
            app=c["app_response"],
            fb=c["feedback"],
        )

    async def report_updates(self):
        """Re-send clocks that gained app response or feedback since."""
        for t in self.timings:
            if t.app_response_t is not None and t.extra.get("reported") != (
                t.app_response_t,
                t.feedback_t,
            ):
                await self.report(t)
                t.extra["reported"] = (t.app_response_t, t.feedback_t)

    async def _turn(self, turn):
        result = await super()._turn(turn)
        await self.report_updates()
        return result

    async def run(self, task):
        result = await super().run(task)
        await self.report_updates()
        return result

    async def raw(self, lines):
        frame = self.ring.newest()
        if not frame or not lines:
            raise ValueError("need a frame and at least one command")
        table = self.elements.for_frame(frame.width, frame.height) if self.elements else None
        commands = [
            parse_line(line, width=frame.width, height=frame.height, elements=table)
            for line in lines
        ]
        if any(
            not isinstance(c, Command) or "\n" in line or "\r" in line
            for c, line in zip(commands, lines)
        ):
            raise ValueError("invalid command batch")
        self.task = "Direct commands"
        had = len(self.timings)
        for i, cmd in enumerate(commands, 1):
            if cmd.verb == "named" and (cmd := await self._bind(cmd)) is None:
                break  # a remembered name that is not on the screen: the caller says why it stopped
            t = self.clock.now()
            await self._dispatch(
                cmd, ActionTiming(1, i, cmd.raw, frame.t, t, t, t, t), frame
            )
            if self.interrupted.is_set() or any(t.extra.get("verdict") == "deny" for t in self.timings[-1:]):
                break
        for t in self.timings[had:]:  # a run with no model has no run_done to write them: the problem list judges these steps
            self._log("timing", **t.to_dict())
        return self.confirmed
