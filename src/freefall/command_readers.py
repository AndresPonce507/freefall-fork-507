"""The readers of the line grammar: one small function per verb, listed in `READERS`.

`commands.parse_line` cleans a line, finds its verb and hands it to the reader
of that verb. A new verb is one reader here and one line in `READERS`; `VERBS`
follows. The grammar itself is described in `freefall.commands`; the same lines
are read by the Mac (`CommandReaders.swift`), and `protocol/commands.cases.json`
holds the lines both must read the same way.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from .act.keys import MODIFIERS, normalize_key, parse_combo
from .commands import (
    _PREFIX,
    INK_VERBS,
    MAX_ELEMENT_ID,
    MAX_LABEL_CHARS,
    MAX_OPEN_CHARS,
    MAX_PAGE_SCROLL,
    MAX_POINT_CHARS,
    MAX_TYPE_CHARS,
    MAX_WAIT_MS,
    Command,
    Parsed,
    Rejected,
    _unquote,
    element_name,
    pointer_command,
    quote,
    split_name,
)

_NUM = r"-?[0-9]+(?:\.[0-9]+)?"
_ELEMENT = re.compile(r"#([0-9]{1,6})\b(.*)$", re.DOTALL)
_RIGHT_CLICKS = {"rightclick", "right_click"}
_LEADS = {"find": r"file\s+", "menu": "", "select": r"(?:last\s+)?"}  # what may come before the quoted text of a reach line
_REACH = {"find": ("file_find", "find file"), "menu": ("menu_run", "menu"), "select": ("select", "select")}


def _unterminated_quote(text: str) -> bool:
    """True when `text` opens a quote that never closes (a cut-off line)."""
    s = text.strip()
    if not s or s[0] not in "\"'":
        return False
    i = 1
    while i < len(s):
        if s[i] == "\\":
            i += 2
            continue
        if s[i] == s[0]:
            return False
        i += 1
    return True


def _nums(tokens: list[str], n: int) -> list[int] | None:
    if len(tokens) < n:
        return None
    out = []
    for t in tokens[:n]:
        if not re.fullmatch(_NUM, t):
            return None
        value = float(t)
        if not -(2**31) <= value <= 2**31 - 1:
            return None
        out.append(round(value))
    return out


def _label(tail: str) -> str | None:
    """An optional quoted label after a point: "" when absent, None when the
    tail is not one short quoted string."""
    tail = tail.strip()
    if tail.startswith(":"):
        tail = tail[1:].strip()
    if not tail:
        return ""
    if not (len(tail) >= 2 and tail[0] in "\"'" and tail[-1] == tail[0]):
        return None
    text = " ".join(_unquote(tail).split())
    if len(text) > MAX_LABEL_CHARS or not text.isprintable():
        return None
    return text


def _is_quoted(text: str) -> bool:
    return len(text) >= 2 and text[0] in "\"'" and text[-1] == text[0]


def _leads_with_number(tokens: list[str]) -> bool:
    return bool(tokens) and re.match(_NUM, tokens[0]) is not None


@dataclass
class Line:
    """A cleaned line on its way to the reader of its verb (`READERS`)."""

    verb: str  # after aliases; `ink circle` is read as `circle`
    word: str  # the verb as written: "Click", "rightclick"
    rest: str
    raw: str
    index: int
    line: str  # as it came in: named lines keep its quotes
    width: int | None
    height: int | None
    elements: Any

    @property
    def tokens(self) -> list[str]:
        return [t for t in re.split(r"[\s,]+", self.rest) if t]

    @property
    def capitalised(self) -> bool:
        return self.word[0].isupper()  # "Type the query into..." is prose, not a command

    def bad(self, reason: str) -> Rejected:
        return Rejected(raw=self.raw, reason=reason, index=self.index)

    def ok(self, verb: str, args: dict[str, Any]) -> Command:
        return Command(verb, args, self.raw, self.index)

    def in_bounds(self, x: int, y: int) -> bool:
        if self.width is None or self.height is None:
            return x >= 0 and y >= 0
        return 0 <= x < self.width and 0 <= y < self.height


def _type_problem(text: str) -> str | None:
    if not text:
        return "type needs text"
    return f"type text longer than {MAX_TYPE_CHARS} chars" if len(text) > MAX_TYPE_CHARS else None


def _point_problem(text: str) -> str | None:
    if text.strip() and len(text) <= MAX_POINT_CHARS and text.isprintable():
        return None
    return f"point needs one short instruction (1-{MAX_POINT_CHARS} printable chars)"


def _open_problem(text: str) -> str | None:
    if text.strip() and len(text) <= MAX_OPEN_CHARS and text.isprintable():
        return None
    return f"open needs an app or folder name (1-{MAX_OPEN_CHARS} printable chars)"


_TEXT_RULES = {"type": _type_problem, "point": _point_problem, "open": _open_problem}


def _read_text(c: Line) -> Parsed | None:
    """`type "text"`, `say "..."`, `done "..."`, `note "..."`, `open "Safari"`, `point "Click Apply"`."""
    rest = c.rest
    if not _is_quoted(rest) and c.capitalised:
        return None
    if rest.startswith(":"):
        rest = rest[1:].strip()
    if _unterminated_quote(rest):
        return c.bad("unterminated quoted string")
    text = _unquote(rest)
    rule = _TEXT_RULES.get(c.verb)
    if rule and (problem := rule(text)):
        return c.bad(problem)
    return c.ok(c.verb, {"text": text})


def _tail_point(c: Line, tail: str):
    label = _label(tail)
    return ("el_point", None, label) if label is not None else c.bad('point #N takes an optional quoted label: point #N "label"')


_PRESS_BARE = "press #N takes no options; use coordinates for right or multiple clicks"
_BARE_TAILS = {"press": ("el_press", _PRESS_BARE), "click": ("el_press", _PRESS_BARE), "focus": ("el_focus", "focus #N takes no options")}


def _tail_bare(c: Line, tail: str):
    kind, refusal = _BARE_TAILS[c.verb]
    return c.bad(refusal) if tail or c.word.lower() in _RIGHT_CLICKS else (kind, None, None)


def _tail_type(c: Line, tail: str):
    if tail.startswith(":"):
        tail = tail[1:].strip()
    if not _is_quoted(tail):
        return c.bad('type #N needs quoted text: type #N "text"')
    text = _unquote(tail)
    problem = _type_problem(text)
    return c.bad(problem) if problem else ("el_type", text, None)


_ELEMENT_TAILS = {"point": _tail_point, "press": _tail_bare, "click": _tail_bare, "focus": _tail_bare, "type": _tail_type}


def _element_in_table(c: Line, n: int, kind: str) -> dict | Rejected:
    if c.elements is None:
        return c.bad("no element table this turn; use coordinates")
    el = c.elements.get(n)
    if not isinstance(el, dict):
        return c.bad(f"no element #{n} in the table")
    if kind not in {"el_focus", "el_point"} and el.get("enabled") is False:
        return c.bad(f"element #{n} is disabled")
    return el


def _element_command(c: Line, n: int, kind: str, el: dict, text: str | None, label: str | None) -> Command:
    args: dict[str, Any] = {"el": n, "element": el, "table": getattr(c.elements, "table", None)}
    if kind == "el_point":
        args["label"] = label or element_name(el)[:MAX_LABEL_CHARS]
        line = f"point #{n}" + (f" {quote(label)}" if label else "")
    elif text is None:
        line = f"{'focus' if kind == 'el_focus' else 'press'} #{n}"
    else:
        args["text"] = text
        line = f"type #{n} {quote(text)}"
    return Command(kind, args, line, c.index, source=c.raw if c.raw != line else None)


def _element_line(c: Line) -> Parsed | None:
    """`press #N`, `click #N`, `type #N "text"`, `focus #N`, `point #N "label"`."""
    m = _ELEMENT.match(c.rest)
    if not m:
        return None if c.capitalised else c.bad(f"{c.verb} needs #N (an element id from the table)")
    n, tail = int(m.group(1)), m.group(2).strip()
    if not 1 <= n <= MAX_ELEMENT_ID:
        return c.bad(f"no element #{n} in the table")
    step = _ELEMENT_TAILS[c.verb](c, tail)
    if isinstance(step, Rejected):
        return step
    el = _element_in_table(c, n, step[0])
    return el if isinstance(el, Rejected) else _element_command(c, n, step[0], el, step[1], step[2])


def _named_line(c: Line) -> Parsed | None:
    """`press "Reply"`, `focus "To"`, `type in "To" "text"`: an element named, not numbered."""
    from .brain.names import named_command  # names imports this module

    exact = _PREFIX.sub("", c.line.strip(), count=1).rstrip("`").strip()
    return named_command(c.verb, c.rest, exact, c.index)


def _read_press(c: Line) -> Parsed | None:
    if (p := _named_line(c)) is not None:
        return p
    if c.rest.startswith("#"):
        return _element_line(c)
    tokens = c.tokens
    if not tokens:
        return c.bad("press needs KEY[+KEY]")
    if "+" not in c.rest and len(tokens) > 1:
        return c.bad("press takes one key or combo")
    combo = parse_combo(c.rest.replace(" ", "")) if "+" in c.rest else parse_combo(tokens[0])
    return c.ok("press", {"keys": combo}) if combo is not None else c.bad(f"unknown key in {c.rest!r}")


def _read_focus(c: Line) -> Parsed | None:
    return p if (p := _named_line(c)) is not None else _element_line(c)


def _read_type(c: Line) -> Parsed | None:
    if (p := _named_line(c)) is not None:
        return p
    return _element_line(c) if c.rest.startswith("#") else _read_text(c)


def _point_at(c: Line) -> Parsed:
    """Guide mode: show a place (the pointer overlay flies there with a label)."""
    pm = re.match(rf"({_NUM})[\s,]+({_NUM})(.*)$", c.rest, re.DOTALL)
    xy = _nums([pm.group(1), pm.group(2)], 2) if pm else None
    if xy is None:
        return c.bad('point needs X Y: point X Y "label"')
    if not c.in_bounds(*xy):
        return c.bad(f"point {xy[0]},{xy[1]} outside screenshot")
    label = _label(pm.group(3))
    if label is None:
        return c.bad('point X Y takes an optional quoted label: point X Y "label"')
    return c.ok("point_at", {"x": xy[0], "y": xy[1], "label": label})


def _read_point(c: Line) -> Parsed | None:
    if c.rest.startswith("#"):
        return _element_line(c)
    return _point_at(c) if re.match(_NUM, c.rest) else _read_text(c)


def _circle(c: Line, v: list[int]) -> Parsed:
    if not c.in_bounds(v[0], v[1]):
        return c.bad(f"circle centre {v[0]},{v[1]} outside screenshot")
    if v[2] <= 0:
        return c.bad("circle needs a positive R")
    return c.ok("circle", {"x": v[0], "y": v[1], "r": v[2]})


def _arrow(c: Line, v: list[int]) -> Parsed:
    if not (c.in_bounds(v[0], v[1]) and c.in_bounds(v[2], v[3])):
        return c.bad("arrow point outside screenshot")
    if (v[0], v[1]) == (v[2], v[3]):
        return c.bad("arrow needs two different points")
    return c.ok("arrow", {"x1": v[0], "y1": v[1], "x2": v[2], "y2": v[3]})


def _highlight(c: Line, v: list[int]) -> Parsed:
    if not c.in_bounds(v[0], v[1]):
        return c.bad(f"highlight corner {v[0]},{v[1]} outside screenshot")
    if v[2] <= 0 or v[3] <= 0:
        return c.bad("highlight needs positive W H")
    return c.ok("highlight", {"x": v[0], "y": v[1], "w": v[2], "h": v[3]})


_SHAPES = {
    "circle": (3, "circle needs X Y R", _circle),
    "arrow": (4, "arrow needs X1 Y1 X2 Y2", _arrow),
    "highlight": (4, "highlight needs X Y W H", _highlight),
}


def _read_shape(c: Line) -> Parsed | None:
    """`circle X Y R`, `arrow X1 Y1 X2 Y2`, `highlight X Y W H`. A line that does
    not start with a number ("Circle the total") is prose."""
    tokens = c.tokens
    if not _leads_with_number(tokens):
        return None
    count, need, shape = _SHAPES[c.verb]
    v = _nums(tokens, count)
    return c.bad(need) if v is None or len(tokens) != count else shape(c, v)


def _read_bare(c: Line) -> Parsed | None:
    """`clear` and `readback` (the Mac reads the draft in his field aloud): a verb with nothing after it."""
    return c.ok(c.verb, {}) if not c.rest else None


def _read_ink(c: Line) -> Parsed | None:
    """`ink circle ...`: the same lines with an `ink ` prefix."""
    sub = re.match(r"([A-Za-z_]+)\b(.*)$", c.rest)
    if not sub or sub.group(1).lower() not in INK_VERBS:
        return None if c.capitalised else c.bad("ink needs circle, arrow, highlight or clear")
    verb = sub.group(1).lower()
    return READERS[verb](replace(c, verb=verb, rest=sub.group(2).strip()))


def _pointer(c: Line, args: dict[str, Any], quoted: str) -> Parsed:
    cmd = pointer_command(c.verb, args, c.raw, c.index, quoted)
    return c.bad(cmd) if isinstance(cmd, str) else cmd


def _read_move(c: Line) -> Parsed | None:
    tokens, quoted = split_name(c.rest) if c.verb == "double" else (c.tokens, "")
    xy = _nums(tokens, 2)
    if xy is None:
        return c.bad(f"{c.verb} needs X Y") if _leads_with_number(tokens) else None
    if not c.in_bounds(*xy):
        return c.bad(f"point {xy[0]},{xy[1]} outside screenshot")
    return _pointer(c, {"x": xy[0], "y": xy[1]}, quoted)


def _read_click(c: Line) -> Parsed | None:
    if c.rest.startswith("#"):
        return _element_line(c)
    if c.word.lower() not in _RIGHT_CLICKS and (p := _named_line(c)) is not None:
        return p  # click "Reply" presses it, as press "Reply" does
    tokens, quoted = split_name(c.rest)
    xy = _nums(tokens, 2)
    if xy is None:
        return c.bad("click needs X Y") if _leads_with_number(tokens) else None
    if not c.in_bounds(*xy):
        return c.bad(f"point {xy[0]},{xy[1]} outside screenshot")
    button, count = ("right" if c.word.lower() in _RIGHT_CLICKS else "left"), 1
    for t in tokens[2:]:
        tl = t.lower()
        if tl in {"left", "right", "middle"}:
            button = tl
        elif re.fullmatch(r"x[1-3]", tl):
            count = int(tl[1:])
        else:
            return c.bad(f"unknown click option {t!r}")
    return _pointer(c, {"x": xy[0], "y": xy[1], "button": button, "count": count}, quoted)


def _read_drag(c: Line) -> Parsed | None:
    v = _nums(c.tokens, 4)
    if v is None:
        return c.bad("drag needs X1 Y1 X2 Y2")
    if not (c.in_bounds(v[0], v[1]) and c.in_bounds(v[2], v[3])):
        return c.bad("drag point outside screenshot")
    return c.ok("drag", {"x1": v[0], "y1": v[1], "x2": v[2], "y2": v[3]})


def _read_scroll(c: Line) -> Parsed | None:
    tokens = c.tokens
    if [t.lower() for t in tokens] in (["down"], ["up"]):
        return _page_scroll(c, tokens[0].lower())
    v = _nums(tokens, 4)
    if v is None:
        return c.bad("scroll needs X Y DX DY")
    if not c.in_bounds(v[0], v[1]):
        return c.bad("scroll point outside screenshot")
    return c.ok("scroll", {"x": v[0], "y": v[1], "dx": v[2], "dy": v[3]})


def _page_scroll(c: Line, direction: str) -> Command:
    """`scroll down` / `scroll up`: one page step at the middle of the frame."""
    dy = MAX_PAGE_SCROLL if direction == "down" else -MAX_PAGE_SCROLL
    x, y = (c.width or 0) // 2, (c.height or 0) // 2
    return Command("scroll", {"x": x, "y": y, "dx": 0, "dy": dy}, f"scroll {x} {y} 0 {dy}", c.index, source=c.raw)


def _read_inspect(c: Line) -> Parsed | None:
    v = _nums(c.tokens, 4)
    if v is None:
        return c.bad("inspect needs X Y W H")
    if v[2] <= 0 or v[3] <= 0:
        return c.bad("inspect needs positive W H")
    return c.ok("inspect", {"x": v[0], "y": v[1], "w": v[2], "h": v[3]})


def _hold_mouse(c: Line, tokens: list[str]) -> Parsed:
    """hold mouse [left|right|middle] / release mouse: press or release a button
    at the current pointer (pair with move for drags)."""
    button = tokens[1].lower() if len(tokens) > 1 else "left"
    if button not in {"left", "right", "middle"}:
        return c.bad(f"unknown mouse button {tokens[1]!r}")
    return c.ok(c.verb, {"key": "mouse", "button": button, "modifier": False})


def _read_hold(c: Line) -> Parsed | None:
    tokens = c.tokens
    if not tokens:
        return c.bad(f"{c.verb} needs KEY")
    if tokens[0].lower() == "mouse":
        return _hold_mouse(c, tokens)
    key = normalize_key(tokens[0])
    if key is None:
        if c.verb == "release" and tokens[0].lower() == "all":
            return c.ok("release", {"key": "all"})
        return c.bad(f"unknown key {tokens[0]!r}")
    if c.verb == "hold" and key not in MODIFIERS:
        return c.bad(f"hold takes a modifier key or mouse, not {tokens[0]!r}")
    return c.ok(c.verb, {"key": key, "modifier": key in MODIFIERS})


def _read_seek(c: Line) -> Parsed | None:
    """`find "text"`, `wait for "text" [seconds]`: the brain looks on the element list itself."""
    from .brain.seek import parse  # seek imports this module

    return parse(c.verb, c.rest, c.raw, c.index)


def _read_reach(c: Line) -> Parsed | None:
    """`find file "name"`, `menu "A > B"` and `select [last] "text"`: one quoted argument, kept exactly; any other `find` is the seek line."""
    lead = re.match(_LEADS[c.verb], c.rest, re.IGNORECASE)
    if not lead:
        return _read_seek(c)
    arg, what = c.rest[lead.end():], _REACH[c.verb][1]
    if not _is_quoted(arg):
        return None if c.capitalised else c.bad(f"{what} needs a quoted name")
    text = _unquote(arg)
    if not (text.strip() and len(text) <= MAX_OPEN_CHARS and text.isprintable()):
        return c.bad(f"{c.verb} needs 1-{MAX_OPEN_CHARS} printable characters")
    return c.ok(_REACH[c.verb][0], {"text": text, **({"last": bool(lead.group().strip())} if c.verb == "select" else {})})


def _read_wait(c: Line) -> Parsed | None:
    if (p := _read_seek(c)) is not None:
        return p
    v = _nums(c.tokens, 1)
    if v is None:
        return c.bad("wait needs MS")
    if not 0 <= v[0] <= MAX_WAIT_MS:
        return c.bad(f"wait must be 0-{MAX_WAIT_MS} ms")
    return c.ok("wait", {"ms": v[0]})


def _read_task(c: Line) -> Parsed | None:
    sub, _, tail = c.rest.partition(" ")
    sub = sub.lower()
    if sub == "add":
        if _unterminated_quote(tail):
            return c.bad("unterminated quoted string")
        text = _unquote(tail)
        return c.ok("task", {"op": "add", "text": text}) if text else c.bad("task add needs text")
    if sub in {"activate", "done"}:
        tid = tail.strip().strip('"')
        if not re.fullmatch(r"[0-9]{1,18}", tid):
            return c.bad(f"task {sub} needs a numeric ID")
        return c.ok("task", {"op": sub, "id": int(tid)})
    return c.bad("task needs add|activate|done")


# One reader per verb. A new verb is one line here and its function; VERBS follows.
READERS: dict[str, Callable[[Line], Parsed | None]] = {
    "move": _read_move, "double": _read_move, "click": _read_click, "drag": _read_drag,
    "scroll": _read_scroll, "inspect": _read_inspect, "press": _read_press, "focus": _read_focus,
    "hold": _read_hold, "release": _read_hold, "wait": _read_wait, "find": _read_reach, "menu": _read_reach, "select": _read_reach, "task": _read_task,
    "type": _read_type, "say": _read_text, "done": _read_text, "note": _read_text, "open": _read_text,
    "point": _read_point, "ink": _read_ink, "circle": _read_shape, "arrow": _read_shape,
    "highlight": _read_shape, "clear": _read_bare, "readback": _read_bare,
}
VERBS = set(READERS)
