"""The scroll grammar: "scroll down 5", "baja un poco", and the words that go on from the last scroll ("again", "a little more", "keep scrolling").

Each answer is (kind, dx, dy, scale): a scroll or a repeat of the last one, in pixels, scaled.
"""
from __future__ import annotations

import re

from . import steer

Step = tuple[str, int, int, float]
REPEAT_WINDOW_S = 15.0
NOTCH_PX = 240  # one scroll notch: 6 lines of 40 px in screenshot space, about a fifth of a browser page (5 lines moved 122 points, measured)
DEFAULT_NOTCHES, MAX_NOTCHES = 4, 30  # four are about two thirds of a page

_SCROLL = re.compile(
    r"^scroll\s*(?:(up|down)\s*)?(?:(?:by\s+)?(\d{1,3})(?:\s+(?:times|notches|steps|lines))?|(a\s+(?:(?:little|tiny)\s+)?bit|a\s+little|a\s+lot|more))?(?:\s+(?:higher|lower|further))?$",
    re.IGNORECASE,
)
_SCROLL_ES = re.compile(r"^(baja|bajar|sube|subir)(?:\s+(?:la\s+pagina|(un\s+poquito|un\s+poco|poquito|poco)|(mucho|bastante)))?(?:\s+mas)?$")
_WAY = r"(?:scroll\s+(up|down)\s+)?"
_SMALL = r"(?:(?:a\s+)?(?:(?:little|tiny|wee)(?:\s+bit)?|bit))"
_REPEAT = re.compile(
    rf"^{_WAY}(?:(again|once\s+more|one\s+more\s+time|same\s+again|(?:the\s+)?same(?:\s+amount)?|scroll\s+more)"
    rf"|((?:just\s+)?{_SMALL}\s+more|just\s+a\s+(?:little|bit)|un\s+po(?:co|quito)(?:\s+mas)?)"
    rf"|(more|faster|m\u00e1s|mas)"
    rf"|((?:just\s+)?{_SMALL}\s+less|less|slower|menos))$",
    re.IGNORECASE,
)
_KEEP = re.compile(
    r"^(?:keep\s+(?:on\s+)?(?:scrolling(?:\s+(up|down))?|going|doing\s+it)|sigue\s+(bajando|subiendo))"
    r"(?:\s+(?P<slow>slowly|despacio))?(?:\s+the\s+same(?:\s+amount)?)?(?:\s+until\s+i\s+(?:stop|say\s+stop))?$",
    re.IGNORECASE,
)
_SIGN = {"down": 1, "bajando": 1, "up": -1, "subiendo": -1}
_SCALES = (1.0, 0.5, 1.5, 0.5)  # the _REPEAT groups after the direction: the same, a little more, more, less


def scroll_es(low: str) -> Step | None:
    m = _SCROLL_ES.match(low)
    if not m:
        return None
    sign = 1 if m[1].startswith("baj") else -1
    return "scroll", 0, sign * (1 if m[2] else 8 if m[3] else DEFAULT_NOTCHES) * NOTCH_PX, 1.0


def scroll(low: str) -> Step | None:
    m = _SCROLL.match(low)
    if not m or not (m[1] or m[3]):  # "scroll a little" goes down; "scroll 5" has no way to go
        return None
    sign = -1 if m.group(1) == "up" else 1
    notches = DEFAULT_NOTCHES
    if m.group(2):
        notches = int(m.group(2))
        if not 1 <= notches <= MAX_NOTCHES:
            return None
    elif m.group(3):
        word = m.group(3)
        notches = 8 if "lot" in word else DEFAULT_NOTCHES if word == "more" else 1
    return "scroll", 0, sign * notches * NOTCH_PX, 1.0


def keeps(clean: str) -> bool:
    """"keep scrolling", "keep going", "sigue bajando": the same scroll, over and over."""
    return _KEEP.match(clean) is not None


def again(low: str, last_scroll, now) -> Step | None:
    """The scroll words that need the last scroll: again, more, less, keep scrolling. Within 15 s of it, but "keep scrolling down" needs none."""
    last = last_scroll[1:] if last_scroll and now is not None and 0 <= now - last_scroll[0] <= REPEAT_WINDOW_S and any(last_scroll[1:]) else None
    if m := _KEEP.match(low):
        sign = _SIGN.get((m[1] or m[2] or "").lower())
        slow = 0.5 if m["slow"] else 1.0  # slowly: half the step
        if sign:
            return "repeat", 0, sign * (abs(last[1]) if last and last[1] else NOTCH_PX), slow
        return ("repeat", last[0], last[1], slow) if last else None
    if last and (s := steer.steer(low, last, NOTCH_PX)):
        return "repeat", s[0], s[1], s[2]
    m = _REPEAT.match(low)
    if m and m[1] and m[3] and not last:  # "scroll down a little more" with no scroll before it: a small one
        return "scroll", 0, _SIGN[m[1].lower()] * NOTCH_PX, 1.0
    if not (m and last):
        return None
    dx, dy = last
    if sign := _SIGN.get((m[1] or "").lower()):
        dx, dy = 0, sign * abs(dy or dx)
    scale = min(1.0, NOTCH_PX / max(abs(dx), abs(dy))) if m[3] else next(k for g, k in zip(m.groups()[1:], _SCALES) if g)  # "a little more": the same small step, one notch at most
    return "repeat", dx, dy, scale
