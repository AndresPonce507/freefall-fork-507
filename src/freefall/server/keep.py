"""Keep scrolling: the last scroll again and again, one small step about every second, as one task he can stop.

Stop, Esc, any other command, his mouse or wheel, the end of the page or MAX_S end the task like any other: this is only
the loop around `Session.run_lines`.
"""
from __future__ import annotations

import asyncio
from math import copysign

from .. import instant
from .problems import CLIENT_WORDS

STEP_S = 1.0  # one step about this often
MAX_S = 120.0  # and it ends by itself after this long
PAGE_PARTS = 5  # a step is at most this part of the page


def step_line(line: str, page: int) -> str:
    """"scroll 5 5 0 -400" -> the same, at most a fifth of a page `page` px high."""
    verb, x, y, dx, dy = line.split()
    return f"{verb} {x} {y} {dx} {int(copysign(min(abs(int(dy)), page // PAGE_PARTS), int(dy)))}"


def at_end(b, why: str | None) -> bool:
    """The page did not move: the Mac said "Already at the bottom", or the scroll failed with no_effect."""
    return why == CLIENT_WORDS["no_effect"] or any("Already at the" in f for f in b.feedback)


async def work(s, t, lines, decider=None, table=None):
    """The lines once; "keep scrolling" step after step until the end of the page or MAX_S. The problem that stopped it, or None."""
    if not instant.keeps(t.title):
        return await s.run_lines(t, lines, decider, table)
    frame = s.ring.newest()
    line = step_line(lines[0], frame.height) if frame else lines[0]
    loop = asyncio.get_running_loop()
    end = loop.time() + MAX_S
    while loop.time() < end:
        due = loop.time() + STEP_S
        if problem := await s.run_lines(t, [line], decider, table, end_ok=True):
            return None if problem.code == "end" else problem
        await asyncio.sleep(max(0.0, due - loop.time()))
    return None
