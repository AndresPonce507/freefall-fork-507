"""Requests from other programs (the MCP over the control socket).

They never choose the model or the checker. With an app connected, each run_task and each
act waits for his yes on screen, in every mode, and one yes covers exactly the lines he read.
Looking at the screen (observe, decide) asks once and then works for five minutes, until a stop.
The app gives up on a question after about 10 s: that is a no.
After a no the program waits 30 s, and after three no's in a row until the app reconnects.
"""

import asyncio
import uuid
from weakref import WeakKeyDictionary, WeakSet

ASK_S = 60
MAX_SHOWN = 300
PAUSE_S = 30
MAX_NOS = 3
LOOK_S = 300
FRAME_S = 2  # the app sends a picture at least every second; a newest one older than this means the screen is not being watched
ARGS = {
    "observe": (), "tasks": (), "stop": (), "task_status": ("id",), "set_mode": ("mode",),
    "run_task": ("text", "mode"), "act": ("lines",), "decide": ("questions",),
}
asking = WeakSet()  # sessions waiting on his answer: no second ask, no mode change
by_other = WeakKeyDictionary()  # session -> ids of the tasks another program started: their sends and deletes wait for his Yes
trust = WeakKeyDictionary()  # session -> _Trust: gone with the app's connection


class _Trust:
    """What he has told other programs on this connection: no's. The window for looking is `session.look_until`."""

    def __init__(self):
        self.nos, self.quiet_until = 0, 0.0


def _vet(req):
    if not isinstance(req, dict) or req.get("op") not in ARGS:
        raise ValueError("unknown operation")
    op, args = req["op"], {k: v for k, v in req.items() if k != "op"}
    if any(args.pop(k, None) is not None for k in ("provider", "decider")):
        raise ValueError("other programs cannot choose the model or the checker")
    if set(args) - set(ARGS[op]):
        raise ValueError("unsupported option")
    text, mode, lines = args.get("text"), args.get("mode"), args.get("lines")
    if op == "run_task" and not (isinstance(text, str) and text.strip() and isinstance(mode, str | None)):
        raise ValueError("invalid request")
    if op == "act" and not (isinstance(lines, list) and lines and all(isinstance(x, str) for x in lines)):
        raise ValueError("invalid request")
    return op, args


def _clean(text):
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def _summary(op, args, mode):
    """Every character he approves, flattened so nothing hides; too long to show is refused."""
    shown = _clean(args["text"]) if op == "run_task" else " · ".join(_clean(x) for x in args["lines"])
    if len(shown) > MAX_SHOWN:
        raise ValueError(f"too long to show him: {len(shown)} characters, at most {MAX_SHOWN}")
    return f"Other program ({mode}): {shown}"


async def _eof(reader):
    while await reader.read(1):
        pass


async def _approved(session, summary, reader):
    key = uuid.uuid4().hex
    await session.label("Waiting for you")
    ask = asyncio.ensure_future(session.request(
        key, "confirm.request", ASK_S, confirm_id=key, cmd_id=None, summary=summary, countdown_s=ASK_S
    ))
    left = asyncio.ensure_future(_eof(reader)) if reader else None
    try:
        done, _ = await asyncio.wait({ask, left} - {None}, return_when=asyncio.FIRST_COMPLETED)
        return ask in done and ask.exception() is None and ask.result() is True
    finally:
        for task in (ask, left):
            if task:
                task.cancel()


async def _ask(session, summary, reader, st):
    if st.nos >= MAX_NOS:
        raise ValueError("he said no three times: no more questions until the app reconnects")
    if session.clock.now() < st.quiet_until:
        raise ValueError("he said no a moment ago: wait before asking again")
    asking.add(session)
    try:
        yes = await _approved(session, summary, reader)
    finally:
        asking.discard(session)
    if yes:
        st.nos = 0
        return
    st.nos, st.quiet_until = st.nos + 1, session.clock.now() + PAUSE_S
    await session.label("Listening")
    raise ValueError("he did not approve this request")


def _recent(session):
    f = session.ring.newest()
    if f is not None and session.clock.now() - f.t > FRAME_S:
        raise ValueError("the last picture of his screen is old: try again in a moment")


def _looking(session, st):
    return session.clock.now() < session.look_until


async def _look(session, op, args, reader, st):
    if session in asking:
        raise ValueError("another request is waiting for his answer")
    if not _looking(session, st):
        await _ask(session, "Other program wants to see your screen", reader, st)
        session.look_until = session.clock.now() + LOOK_S
    _recent(session)
    result = await session.call(op, **args)
    if not _looking(session, st):  # the five minutes ended, or a stop came, while it was taken
        raise ValueError("the time to look ended")
    return result


async def _act(session, op, args, reader, st):
    mode = (args.get("mode") if op == "run_task" else None) or session.mode
    if session in asking:
        raise ValueError("another request is waiting for his answer")
    session.idle()
    session.validate_mode(mode)
    before = session.mode
    await _ask(session, _summary(op, args, mode), reader, st)
    session.idle()  # nothing awaits from here to the call: the yes is for this mode, now
    session.validate_mode(mode)
    if session.mode != before:
        raise ValueError("the mode changed while he was asked")
    _recent(session)
    result = await session.call(op, **args)
    if op == "run_task":  # no wait between the task starting and this line: its first question comes after
        by_other.setdefault(session, set()).add(result["task_id"])
    return result


async def call(session, req, reader=None):
    op, args = _vet(req)
    if session.local:  # no app on screen to ask: dry-run only, by the session's own rules
        return await session.call(op, **args)
    st = trust.get(session) or trust.setdefault(session, _Trust())
    if op == "set_mode" and session in asking:
        raise ValueError("another request is waiting for his answer")
    if op in ("observe", "decide"):
        return await _look(session, op, args, reader, st)
    if op in ("run_task", "act"):
        return await _act(session, op, args, reader, st)
    return await session.call(op, **args)
