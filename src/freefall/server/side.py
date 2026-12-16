"""Volume, mute, the music and a screenshot run beside the task that is running: they change nothing it is doing."""
from __future__ import annotations

import uuid

from .. import quick
from ..commands import Command, parse_line
from ..safety.offline import offline_verdict
from .listen import step

PREFIX = "side_"  # a step sent beside the task has an id of its own: the task's command keeps its id
ACK_S = 10  # the Mac runs one step at a time, so this one waits behind the task's step
KEYS = {row.keys for row in quick.MEDIA} - {("f11",)}  # not "show the desktop": it moves the task's windows


def _media(line: str, app) -> bool:
    cmd = parse_line(line)
    return isinstance(cmd, Command) and cmd.verb == "press" and tuple(cmd.args["keys"]) in KEYS and offline_verdict(cmd, app=app, table=None, after=None).action == "allow"


def media_lines(parts, screen) -> list[str] | None:
    """The lines of his words when every clause is one of those keys and the guard allows it, else None."""
    steps = [step(c, screen) for c in parts]
    lines = [line for st in steps if st for line in st.lines]
    return lines if parts and all(st and not st.why for st in steps) and all(_media(line, screen.app) for line in lines) else None


async def press(s, parts, screen) -> bool:
    """True when his words were only such keys and a task runs: they were sent beside it. False: nothing was sent."""
    running = s.current is not None or bool(s.job and not s.job.done())
    frame = s.ring.newest()
    if not running or frame is None or s.mode == "guide" or not (lines := media_lines(parts, screen)):
        return False
    s.validate_mode(s.mode)
    for line in lines:
        key = PREFIX + uuid.uuid4().hex
        reply = await s.request(key, "computer.commands", ACK_S, cmds=[{"cmd_id": key, "line": line, "seq": frame.seq, "frame_seq": frame.seq, "mode": s.mode}])
        if not reply or reply.get("ok") is not True:
            raise ValueError(f"The Mac did not do that: {(reply or {}).get('error') or 'no answer'}")
    return True
