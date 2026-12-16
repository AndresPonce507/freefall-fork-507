"""Steering words said right after a scroll: "back", "too far", "the other way", "up a little", "no up". Whole phrases only; bare "go back" stays the browser's Back."""
from __future__ import annotations

import re

_STEER = re.compile(
    r"^(?:(?:scroll\s+)?back(?:\s+(?P<d1>up|down))?(?:\s+(?P<s1>a\s+little|a\s+bit))?|no,?\s+(?P<d2>up|down)|(?P<d3>up|down)\s+(?P<s3>a\s+little|a\s+bit)"
    r"|(?P<flip>the\s+other\s+way)|(?:that'?s\s+)?(?P<far>too\s+(?:far|much)))$")


def steer(low: str, last: tuple[int, int], notch: int) -> tuple[int, int, float] | None:
    """The (dx, dy, scale) of the scroll `low` asks for after one of `last`: the way back, half of it when too far, or a named way (one `notch` for "a little")."""
    if not (m := _STEER.match(low)):
        return None
    if way := m["d1"] or m["d2"] or m["d3"]:
        return 0, (1 if way == "down" else -1) * (notch if m["s1"] or m["s3"] else abs(last[1] or last[0])), 1.0
    return -last[0], -last[1], 0.5 if m["far"] else 1.0
