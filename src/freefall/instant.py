"""Instant commands: a small English grammar matched before any model call.

    open <app or folder>       -> open "<name>"
    open <site> | go to <site> -> open "https://..." (a short table of everyday sites)
    go to <address> [on chrome] -> open "https://<address>" (after open "Google Chrome" when a browser is named)
    scroll up|down [N]         -> scroll X Y 0 DY   (N notches of 6 lines, default 4)
    next tab | previous tab    -> press control+tab | press control+shift+tab
    zoom in | zoom out         -> press cmd+= | press cmd+-
    press <key chord>          -> press <chord>
    click | double click | right click   -> at the pointer
    type <text>                -> type "<text>"
    again | a little more      -> within 15 s of a scroll: the same scroll
                                  (a little more: half of it)
    more | less | the same amount | un poquito | más | menos
                               -> within 15 s of a scroll: one and a half times, half of it, the same, half of it
    back | too far | the other way | up a little | no up   -> within 15 s of a scroll: the way back, half of it, or the named way (steer.py)
    keep scrolling [down] | keep going | keep doing it | sigue bajando
                               -> the same scroll, again and again (server/keep.py)
    change X to Y | replace X with Y | cambia X por Y
                               -> select "X", then type "Y" (one to three plain words each; edit.py)

    new tab, close tab, reload, go back, full screen, ...   (quick.py: the keys, only in an app where they mean that)
    google X | search youtube for X | busca X en google      -> open "<results page>"
    <quick> and <quick>        -> both, in order (only when each is a quick command alone)
    abre, ve a, baja, sube, escribe, presiona, haz clic, acércate ...   the same, in Spanish

A match becomes ordinary command lines. The session runs them through the
safety gate and its mode (dry-run, background, drive) exactly like lines a
model wrote. Anything else, including a phrase that only looks like one of
these ("open the settings and turn on dark mode", "type a reply to Anna"),
returns None and goes to the model as before. No model, network or key is
needed for a match.
"""
from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass

from . import apps, edit, quick, scroll_said, sites, typed
from .act.keys import parse_combo
from .commands import MAX_TYPE_CHARS, quote
from .framepoint import pointer_in_frame  # noqa: F401  (asked here by the session and the tests)
from .scroll_said import NOTCH_PX  # noqa: F401  (asked here by the tests)
from .sites import SITES
from .textfold import fold
from .typed import ARTICLE as _ARTICLE
from .typed import HESITATION as _HESITATION
from .typed import repair as _repair  # noqa: F401  (edit.py asks for it here)

MAX_OPEN_CHARS = 60

# Words that make a phrase a task for the model rather than an instant command.
_TASKY = re.compile(r"\b(and|then|in|into|on|onto|to|with|for|from|at|about|after|before|until|so|that|which|if)\b|[,;:!?]", re.I)
_OPEN_NAME = re.compile(r"^[\w .'&+~/-]+$")
# Words that mean nothing before or after a request: the one list instant, reflex and early share.
FILLERS = ("ok", "okay", "so", "um", "uh", "hey", "now", "please", "freefall", "good", "great", "perfect", "nice", "can you", "could you", "would you", "i need you to", "i want you to", "oye", "pues", "puedes", "por favor")
FILLER = "|".join(FILLERS)
_LEADING = re.compile(rf"^(?:(?:{FILLER})[,\s]+)+", re.I)
_TAB = re.compile(r"^(?:(?:go|switch)\s+to\s+)?(?:the\s+|la\s+)?(?:(next|previous|prev|siguiente|anterior)\s+(?:tab|pestana)|(?:tab|pestana)\s+(siguiente|anterior))$", re.I)
_LAST_TAB = re.compile(r"^(?:(?:go|switch)\s+to\s+)?(?:the\s+)?(?:last\s+tab|ultima\s+pestana)$")
_ZOOM = re.compile(r"^(?:zoom\s+(in|out)(?:\s+a\s+(?:little\s+)?bit|\s+a\s+little)?|(acerca(?:te|lo)?)|aleja(?:te|lo)?)$", re.I)
_CLICK = re.compile(
    r"^(?:(double[\s-]?click|right[\s-]?click|click)(?:\s+(?:here|there|it|that))?"
    r"|(?:haz\s+)?(doble\s+)?cli(?:c|ck)(\s+derecho)?(?:\s+(?:aqui|ahi|alli|en\s+(?:eso|esto|aqui|ahi)))?)$", re.I)
_SELECTS = {"select": "select {}", "selectlast": "select last {}", "readback": "readback"}  # the Mac picks the text in his field (`last`: the piece at its end) or reads it aloud


class InstantError(ValueError):
    """A matched command that cannot run here; the message is for the user."""


@dataclass(frozen=True)
class Intent:
    kind: str  # open | scroll | press | click | type | repeat | seq | select | selectlast | readback
    text: str = ""  # open: the name; type: the text
    then: str = ""  # open: a web address to open once `text` (a browser) is open
    keys: tuple[str, ...] = ()
    dx: int = 0
    dy: int = 0
    button: str = "left"
    count: int = 1
    scale: float = 1.0  # repeat: 1 = again, 0.5 = a little more or less, 1.5 = more
    parts: tuple[Intent, ...] = ()  # seq: two quick commands, run in this order


def without_fillers(text: str) -> str:
    """`text` without the fillers it begins with and a "please" that ends it."""
    return re.sub(r"[,\s]+(?:please|por favor)$", "", _LEADING.sub("", text), flags=re.I)


def _clean(text: str) -> str:
    return without_fillers(text.strip().replace("’", "'").rstrip(" .!")).rstrip(" .!,").strip()


@dataclass(frozen=True)
class _Said:
    """What he said, cleaned, and what is known when he said it."""

    s: str
    low: str  # lower case, no accents
    verb: str
    rest: str
    last_scroll: tuple[float, int, int] | None
    now: float | None
    app: str | None
    menu: Sequence[dict]
    listed: frozenset = frozenset()  # words of the controls listed on screen: a page's own Play button wins over the media key


def _quick(a: _Said) -> Intent | None:
    keys = quick.row(a.low, a.app, a.menu, a.listed)
    return Intent("press", keys=keys) if keys else None


def _search(a: _Said) -> Intent | None:
    if a.low in SITES and a.low.startswith("google "):
        return Intent("open", text=SITES[a.low])
    url = quick.search(a.s, a.app)
    return Intent("open", text=url) if url else None


def _visit_said(a: _Said) -> Intent | None:
    found = sites.visit(a.s)
    return Intent("open", text=found[0], then=found[1]) if found else None


def _app_name(rest: str) -> tuple[str, bool] | None:
    """The name after "open" and whether he said "folder"; None when it reads like a sentence, not a name."""
    name = re.sub(r"^(the|my)\s+", "", _HESITATION.sub("", rest), flags=re.I).strip()
    name = re.sub(r"\s+(?:desktop\s+)?(app|application)$", "", name, flags=re.I).strip()
    name, folder = re.subn(r"\s+folder$", "", name, flags=re.I)
    name = apps.FOLDERS_ES.get(fold(name).lower(), name)
    sentence = (
        not name or len(name) > MAX_OPEN_CHARS or len(name.split()) > 4 or not _OPEN_NAME.match(name) or (_ARTICLE.match(name) and name.lower() not in SITES)
        or _TASKY.search(name) or name.lower() in {"tab", "window", "it", "this", "that", "up", "a new tab", "new tab"}
    )
    return None if sentence else (name, bool(folder))


def _open(a: _Said) -> Intent | None:
    """"open Messages", and "go to Messages" for an app alone; an app said slightly off ("whats app") is opened by its own name; "my X folder" only a folder."""
    go = a.verb in ("go", "switch") and a.rest[:3].lower() == "to "
    named = _app_name(a.rest[3:] if go else a.rest) if go or a.verb in ("open", "opens", "launch") else None
    if named is None:
        return None
    name, folder = named
    if folder:
        found = apps.folder(name)
        return Intent("open", text=found) if found else None
    if go:  # a listed control by that name is the page's own: the buttons are tried next
        found = None if quick.words_of(name) & a.listed else apps.resolve(name, loose=True)
        return Intent("open", text=found) if found else None
    if name.lower() in SITES:
        return Intent("open", text=SITES[name.lower()])
    target = name if apps.opens(name) else apps.resolve(name, loose=True)
    return Intent("open", text=target) if target else None


def _tab(a: _Said) -> Intent | None:
    if _LAST_TAB.match(a.low):  # cmd+9 is the last tab in a browser
        return Intent("press", keys=("cmd", "9")) if quick.words_of(a.app) & quick.WEB else None
    m = _TAB.match(a.low)
    if not m:
        return None
    keys = ("control", "tab") if (m[1] or m[2]) in ("next", "siguiente") else ("control", "shift", "tab")
    return Intent("press", keys=keys)


def _zoom(a: _Said) -> Intent | None:
    m = _ZOOM.match(a.low)
    if not m:
        return None
    return Intent("press", keys=("cmd", "=") if m[1] == "in" or m[2] else ("cmd", "-"))


def _press(a: _Said) -> Intent | None:
    if a.verb not in ("press", "hit") or not a.rest:
        return None
    chord = re.sub(r"^(the\s+)", "", a.rest, flags=re.I)
    chord = re.sub(r"\s+(key|keys|arrow)$", "", chord, flags=re.I).strip()
    words = chord.replace("+", " ").split()
    if not words or len(words) > 5:
        return None
    keys = parse_combo("+".join(quick.key_words(words)))
    return Intent("press", keys=tuple(keys)) if keys is not None else None


def _click(a: _Said) -> Intent | None:
    m = _CLICK.match(a.low)
    if not m:
        return None
    word = (m.group(1) or ("doubleclick" if m.group(2) else "rightclick" if m.group(3) else "click")).replace("-", "").replace(" ", "")
    if word == "doubleclick":
        return Intent("click", count=2)
    return Intent("click", button="right") if word == "rightclick" else Intent("click")


def _scrolled(step: scroll_said.Step | None) -> Intent | None:
    return Intent(step[0], dx=step[1], dy=step[2], scale=step[3]) if step else None


def _scroll_es(a: _Said) -> Intent | None:
    return _scrolled(scroll_said.scroll_es(a.low))


def _scroll(a: _Said) -> Intent | None:
    return _scrolled(scroll_said.scroll(a.low))


def _repeat(a: _Said) -> Intent | None:
    return _scrolled(scroll_said.again(a.low, a.last_scroll, a.now))


def _edit(a: _Said) -> Intent | None:
    if edit.reads_back(a.low):
        return Intent("readback")
    changed = edit.change(a.s)
    return Intent("seq", parts=(Intent("select", text=changed[0]), Intent("type", text=changed[1]))) if changed else None


_ONE = (_quick, _search, _visit_said, _open, _scroll_es, _repeat, _scroll, _tab, _zoom, _press, _click, _edit)
_AND = re.compile(r"\s+(?:(?:and|y)\s+|(?=(?:scroll|baja|sube)\s))", re.I)  # "and", or a scroll said right after a scroll


def _one(s: str, last_scroll, now, app, menu, listed=frozenset()) -> Intent | None:
    s = quick.english(s)
    verb, _, rest = s.partition(" ")
    verb, rest = verb.lower().rstrip(",."), rest.strip()
    if verb in ("type", "write") and rest:
        body = typed.text(rest)
        return None if body is None else Intent("type", text=body)
    s = s.strip("\u00bf\u00a1 ").rstrip(" ?,.!")
    a = _Said(s, fold(s).lower(), verb, rest.rstrip(" ?,.!"), last_scroll, now, app, menu, listed)
    return next((i for f in _ONE if (i := f(a))), None)


def _both(s: str, last_scroll, now, app, menu, listed=frozenset()) -> Intent | None:
    """Two quick commands joined by "and" or "y", run in order; a typed text keeps its "and"."""
    split = _AND.search(s)
    if not split or quick.english(s).lower().startswith("type "):
        return None
    first = _one(s[: split.start()], last_scroll, now, app, menu, listed)
    if first is None or first.kind in ("type", "repeat"):
        return None
    went = (now, 0, first.dy) if first.kind == "scroll" and now is not None else last_scroll  # "a little more" goes on from the scroll before it
    after = first.text if first.kind == "open" and "://" not in first.text else app  # the second is judged where the first lands
    tail, where = s[split.end() :], (after, menu if after == app else (), listed if after == app else frozenset())
    second = _one(tail, went, now, *where) or (_one("open " + tail, last_scroll, now, *where) if first.kind == "open" else None)  # "open Safari and Notes"
    if second is None or second.kind == "type" or (second.kind == "repeat" and first.kind != "scroll") or first.kind == "open" and _acts(second):
        return None  # after an open the list is the old app's: Return, Space or a send shortcut would be judged on it
    return Intent("seq", parts=(first, second))


def _acts(i: Intent) -> bool:
    keys = set(i.keys)
    return i.kind == "press" and bool(keys & {"return", "space"} or keys >= {"cmd", "shift", "d"} or keys in ({"control", "m"}, {"control", "j"}))


def match(text: str, *, last_scroll: tuple[float, int, int] | None = None, now: float | None = None,
          app: str | None = None, menu: Sequence[dict] = (), listed: frozenset = frozenset()) -> Intent | None:
    """The instant command `text` asks for, or None (send it to the model).

    `last_scroll` is (time, dx, dy) of the last scroll that ran in this
    session; "again" and "a little more" match only within 15 s of it.
    `app` is the front app and `menu` its shortcuts: some commands (close tab,
    reload) run only where their keys mean that, so they need `app`. `listed` is quick.names(the screen's list): play and pause give
    way to a listed Play or Pause button.
    """
    if not isinstance(text, str) or "\n" in text.strip() or len(text) > MAX_TYPE_CHARS + 16:
        return None
    s = _clean(text)
    return (_one(s, last_scroll, now, app, menu, listed) or _both(s, last_scroll, now, app, menu, listed)) if s else None


def keeps(text: str) -> bool:
    """"keep scrolling", "keep going", "sigue bajando": the same scroll, over and over."""
    return scroll_said.keeps(_clean(text))


def _scaled(v: int, k: float) -> int:
    """`v` times `k`, at least one 40 px line, same direction."""
    if not v:
        return 0
    return int(math.copysign(max(40, round(abs(v) * k)), v))


def plan(intent: Intent, width: int, height: int, pointer: tuple[int, int] | None = None) -> list[str]:
    """Command lines for `intent` on a frame of `width` x `height` pixels.

    `pointer` is the user's pointer in that frame's pixels, or None when it
    is unknown or outside the frame. Scrolls land at the pointer when known
    (the pointer then does not jump), else at the frame centre. A click
    needs the pointer.
    """
    if width <= 0 or height <= 0:
        raise InstantError("no screen frame yet")
    if pointer is not None and not (0 <= pointer[0] < width and 0 <= pointer[1] < height):
        pointer = None
    x, y = pointer if pointer is not None else (width // 2, height // 2)
    k = intent.kind
    if k == "seq":
        return [line for part in intent.parts for line in plan(part, width, height, pointer)]
    if k == "scroll":
        return [f"scroll {x} {y} {intent.dx} {intent.dy}"]
    if k == "repeat":
        return [f"scroll {x} {y} {_scaled(intent.dx, intent.scale)} {_scaled(intent.dy, intent.scale)}"]
    if k == "press":
        return ["press " + "+".join(intent.keys)]
    if k == "type":
        return ["type " + quote(intent.text)] if intent.text else []
    if k == "open":
        return ["open " + quote(t) for t in (intent.text, intent.then) if t]
    if k in _SELECTS:
        return [_SELECTS[k].format(quote(intent.text))]
    if k == "click":
        return [_click_line(intent, pointer, x, y)]
    raise InstantError(f"unknown instant command {k!r}")


def _click_line(intent: Intent, pointer, x: int, y: int) -> str:
    if pointer is None:
        raise InstantError("Point at what to click, then hold the talk keys and say “click”: "
                           "the pointer is not over the screen Freefall sees.")
    if intent.count == 2:
        return f"double {x} {y}"
    return f"click {x} {y}" + (" right" if intent.button == "right" else "")
