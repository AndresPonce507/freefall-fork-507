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
    keep scrolling [down] | keep going | keep doing it | sigue bajando
                               -> the same scroll, again and again (server/keep.py)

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
from dataclasses import dataclass

from . import apps
from .act.keys import parse_combo
from .commands import MAX_TYPE_CHARS, quote

REPEAT_WINDOW_S = 15.0
NOTCH_PX = 240  # one scroll notch: 6 lines of 40 px in screenshot space, about a fifth of a browser page (5 lines moved 122 points, measured)
DEFAULT_NOTCHES = 4  # about two thirds of a page
MAX_NOTCHES = 30
MAX_OPEN_CHARS = 60

# Words that make a phrase a task for the model rather than an instant command.
_TASKY = re.compile(r"\b(and|then|in|into|on|onto|to|with|for|from|at|about|after|before|until|so|that|which|if)\b|[,;:!?]", re.I)
_ARTICLE = re.compile(r"^(a|an|the|my|some|this|that|new)\b", re.I)
_MARKS = {"comma": ",", "period": ".", "question mark": "?", "exclamation mark": "!", "exclamation point": "!"}
_SPOKEN_MARK = re.compile(rf"\s*\b({'|'.join(_MARKS)})\b", re.I)
_LINE_BREAK = re.compile(r"\bnew\s*(?:line|paragraph)\b", re.I)
_NOISE = re.compile(r"\b(?:um+|uh+|er+|erm|hmm+|eh|type|press|click|enter|return)\b|\beste\s*$", re.I)  # words that are not text; "este" only as the last one
_OPEN_NAME = re.compile(r"^[\w .'&+~/-]+$")
_GO = re.compile(r"^(?:go|navigate)\s+to\s+(.+)$", re.I)
# A web address he names: labels and a known ending; "dot" between words is ".". A browser by its spoken name.
ENDINGS = "com|org|net|io|ai|co|dev|app|gov|edu|tv|me|info|pa|es|uk|mx|de|fr|br|ar|cl|pe"
BROWSERS = {"chrome": "Google Chrome", "google chrome": "Google Chrome", "safari": "Safari", "firefox": "Firefox", "arc": "Arc",
            "edge": "Microsoft Edge", "brave": "Brave Browser", "opera": "Opera"}
_DOT = re.compile(rf"\s+dot\s+(?=(?:{ENDINGS})\b)", re.I)
_VISIT = re.compile(
    rf"^(?:(?:go|navigate)\s+to\s+|open\s+|take\s+me\s+to\s+|visit\s+)?(?:https?://)?((?:[a-z0-9-]+\.)+(?:{ENDINGS})(?:/[\w.~+-]*)*)"
    rf"(?:\s+(?:on|in|with|using)\s+(?:the\s+)?({'|'.join(BROWSERS)})(?:\s+browser)?)?$", re.I)
# Everyday sites, by the name people say. One table: add a row, not a phrase.
SITES = {
    "gmail": "https://mail.google.com", "google": "https://www.google.com",
    "google docs": "https://docs.google.com", "google drive": "https://drive.google.com",
    "google sheets": "https://docs.google.com/spreadsheets", "google slides": "https://docs.google.com/presentation",
    "google calendar": "https://calendar.google.com", "google maps": "https://maps.google.com",
    "google translate": "https://translate.google.com", "youtube": "https://www.youtube.com",
    "whatsapp web": "https://web.whatsapp.com", "slack web": "https://app.slack.com",
    "facebook": "https://www.facebook.com", "instagram": "https://www.instagram.com",
    "linkedin": "https://www.linkedin.com", "github": "https://github.com", "netflix": "https://www.netflix.com",
    "amazon": "https://www.amazon.com", "wikipedia": "https://www.wikipedia.org", "reddit": "https://www.reddit.com",
}
# Words that mean nothing before or after a request: the one list instant, reflex and early share.
FILLERS = ("ok", "okay", "so", "um", "uh", "hey", "now", "please", "freefall", "good", "great", "perfect", "nice", "can you", "could you", "would you")
FILLER = "|".join(FILLERS)
_LEADING = re.compile(rf"^(?:(?:{FILLER})[,\s]+)+", re.I)
_SCROLL = re.compile(
    r"^scroll\s+(up|down)(?:\s+(?:by\s+)?(\d{1,3})(?:\s+(?:times|notches|steps|lines))?|\s+(a\s+(?:(?:little|tiny)\s+)?bit|a\s+little|a\s+lot|more))?$",
    re.I,
)
_TAB = re.compile(r"^(?:(?:go|switch)\s+to\s+)?(?:the\s+)?(next|previous|prev)\s+tab$", re.I)
_ZOOM = re.compile(r"^zoom\s+(in|out)$", re.I)
_CLICK = re.compile(r"^(double[\s-]?click|right[\s-]?click|click)(?:\s+(?:here|there|it|that))?$", re.I)
_WAY = r"(?:scroll\s+(up|down)\s+)?"
_SMALL = r"(?:(?:a\s+)?(?:(?:little|tiny|wee)(?:\s+bit)?|bit))"
_REPEAT = re.compile(
    rf"^{_WAY}(?:(again|once\s+more|one\s+more\s+time|same\s+again|(?:the\s+)?same(?:\s+amount)?|scroll\s+more)"
    rf"|((?:just\s+)?{_SMALL}\s+more|just\s+a\s+(?:little|bit)|un\s+poquito)"
    rf"|(more|m\u00e1s|mas)"
    rf"|((?:just\s+)?{_SMALL}\s+less|less|menos))$",
    re.I,
)
_KEEP = re.compile(
    r"^(?:keep\s+(?:on\s+)?(?:scrolling(?:\s+(up|down))?|going|doing\s+it)|sigue\s+(bajando|subiendo))"
    r"(?:\s+the\s+same(?:\s+amount)?)?(?:\s+until\s+i\s+(?:stop|say\s+stop))?$",
    re.I,
)
_SIGN = {"down": 1, "bajando": 1, "up": -1, "subiendo": -1}
_SCALES = (1.0, 0.5, 1.5, 0.5)  # the _REPEAT groups after the direction: the same, a little more, more, less


class InstantError(ValueError):
    """A matched command that cannot run here; the message is for the user."""


@dataclass(frozen=True)
class Intent:
    kind: str  # open | scroll | press | click | type | repeat
    text: str = ""  # open: the name; type: the text
    then: str = ""  # open: a web address to open once `text` (a browser) is open
    keys: tuple[str, ...] = ()
    dx: int = 0
    dy: int = 0
    button: str = "left"
    count: int = 1
    scale: float = 1.0  # repeat: 1 = again, 0.5 = a little more or less, 1.5 = more


def without_fillers(text: str) -> str:
    """`text` without the fillers it begins with and a "please" that ends it."""
    return re.sub(r"[,\s]+please$", "", _LEADING.sub("", text), flags=re.I)


def _clean(text: str) -> str:
    return without_fillers(text.strip().replace("’", "'").rstrip(" .!")).rstrip(" .!,").strip()


def _quoted(s: str) -> str | None:
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'“":
        return s[1:-1]
    if len(s) >= 2 and s[0] == "“" and s[-1] == "”":
        return s[1:-1]
    return None


def _visit(s: str) -> Intent | None:
    """"go to bloomberg dot com on chrome": the address, after the browser when one is named."""
    if (m := _GO.match(s)) and m[1].strip().lower() in SITES:
        return Intent("open", text=SITES[m[1].strip().lower()])
    if not (site := _VISIT.match(_DOT.sub(".", s))):
        return None
    host, _, path = site[1].partition("/")
    url = f"https://{host.lower()}" + (f"/{path}" if path else "")
    return Intent("open", text=BROWSERS[site[2].lower()], then=url) if site[2] else Intent("open", text=url)


def match(text: str, *, last_scroll: tuple[float, int, int] | None = None, now: float | None = None) -> Intent | None:
    """The instant command `text` asks for, or None (send it to the model).

    `last_scroll` is (time, dx, dy) of the last scroll that ran in this
    session; "again" and "a little more" match only within 15 s of it.
    """
    if not isinstance(text, str) or "\n" in text.strip() or len(text) > MAX_TYPE_CHARS + 16:
        return None
    s = _clean(text)
    if not s:
        return None
    low = s.lower()
    verb, _, rest = s.partition(" ")
    verb = verb.lower()
    rest = rest.strip()

    if verb == "type" and rest:
        q = _quoted(rest)
        if q is not None:
            body = q
        else:
            # Unquoted: literal text only when it does not read like a task
            # ("type a reply to Anna" goes to the model; quote it to type it).
            body = rest
            if _ARTICLE.match(body) or _TASKY.search(body) or _LINE_BREAK.search(body) or _NOISE.search(body):
                return None
            body = _SPOKEN_MARK.sub(lambda m: _MARKS[m[1].lower()], body)
        if not body or len(body) > MAX_TYPE_CHARS or "\n" in body or not body.isprintable():
            return None
        return Intent("type", text=body)

    if intent := _visit(s):
        return intent

    if verb == "open" and rest:
        name = re.sub(r"^(the|my)\s+", "", rest, flags=re.I).strip()
        name = re.sub(r"\s+(app|application)$", "", name, flags=re.I).strip()
        name = re.sub(r"\s+folder$", "", name, flags=re.I).strip()
        if name.lower() in SITES:
            return Intent("open", text=SITES[name.lower()])
        if (
            not name
            or len(name) > MAX_OPEN_CHARS
            or len(name.split()) > 4
            or not _OPEN_NAME.match(name)
            or _ARTICLE.match(name)
            or _TASKY.search(name)
            or name.lower() in {"tab", "window", "it", "this", "that", "up", "a new tab", "new tab"}
            or not apps.opens(name)
        ):
            return None
        return Intent("open", text=name)

    m = _SCROLL.match(low)
    if m:
        sign = 1 if m.group(1) == "down" else -1
        notches = DEFAULT_NOTCHES
        if m.group(2):
            notches = int(m.group(2))
            if not 1 <= notches <= MAX_NOTCHES:
                return None
        elif m.group(3):
            word = m.group(3)
            notches = 8 if "lot" in word else DEFAULT_NOTCHES if word == "more" else 1
        return Intent("scroll", dy=sign * notches * NOTCH_PX)

    m = _TAB.match(low)
    if m:
        keys = ("control", "tab") if m.group(1) == "next" else ("control", "shift", "tab")
        return Intent("press", keys=keys)

    m = _ZOOM.match(low)
    if m:
        return Intent("press", keys=("cmd", "=") if m.group(1) == "in" else ("cmd", "-"))

    if verb == "press" and rest:
        chord = re.sub(r"^(the\s+)", "", rest, flags=re.I)
        chord = re.sub(r"\s+(key|keys)$", "", chord, flags=re.I).strip()
        words = chord.replace("+", " ").split()
        if not words or len(words) > 5:
            return None
        keys = parse_combo("+".join(words))
        if keys is None:
            return None
        return Intent("press", keys=tuple(keys))

    m = _CLICK.match(low)
    if m:
        word = m.group(1).replace("-", "").replace(" ", "")
        if word == "doubleclick":
            return Intent("click", count=2)
        if word == "rightclick":
            return Intent("click", button="right")
        return Intent("click")

    return _again(low, last_scroll, now)


def keeps(text: str) -> bool:
    """"keep scrolling", "keep going", "sigue bajando": the same scroll, over and over."""
    return _KEEP.match(_clean(text)) is not None


def _again(low: str, last_scroll, now) -> Intent | None:
    """The scroll words that need the last scroll: again, more, less, keep scrolling. Within 15 s of it, but "keep scrolling down" needs none."""
    last = last_scroll[1:] if last_scroll and now is not None and 0 <= now - last_scroll[0] <= REPEAT_WINDOW_S and any(last_scroll[1:]) else None
    if m := _KEEP.match(low):
        sign = _SIGN.get((m[1] or m[2] or "").lower())
        if sign:
            return Intent("repeat", dy=sign * (abs(last[1]) if last and last[1] else NOTCH_PX))
        return Intent("repeat", dx=last[0], dy=last[1]) if last else None
    m = _REPEAT.match(low)
    if not (m and last):
        return None
    dx, dy = last
    if sign := _SIGN.get((m[1] or "").lower()):
        dx, dy = 0, sign * abs(dy or dx)
    scale = next(k for g, k in zip(m.groups()[1:], _SCALES) if g)
    return Intent("repeat", dx=dx, dy=dy, scale=scale)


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
    if k == "scroll":
        return [f"scroll {x} {y} {intent.dx} {intent.dy}"]
    if k == "repeat":
        return [f"scroll {x} {y} {_scaled(intent.dx, intent.scale)} {_scaled(intent.dy, intent.scale)}"]
    if k == "press":
        return ["press " + "+".join(intent.keys)]
    if k == "type":
        return ["type " + quote(intent.text)]
    if k == "open":
        return ["open " + quote(t) for t in (intent.text, intent.then) if t]
    if k == "click":
        if pointer is None:
            raise InstantError("Point at what to click, then hold the talk keys and say “click”: "
                               "the pointer is not over the screen Freefall sees.")
        if intent.count == 2:
            return [f"double {x} {y}"]
        return [f"click {x} {y}" + (" right" if intent.button == "right" else "")]
    raise InstantError(f"unknown instant command {k!r}")


def pointer_in_frame(gx: float, gy: float, frame, displays: dict) -> tuple[int, int] | None:
    """Global Quartz point -> pixels of `frame`, or None when outside it.

    A cropped frame (target-app capture) carries `region` [x, y, w, h] in
    global points; a whole-display frame maps through its display's origin
    and size from `session.create`.
    """
    if not (isinstance(gx, (int, float)) and isinstance(gy, (int, float)) and math.isfinite(gx) and math.isfinite(gy)):
        return None
    region = frame.meta.get("region")
    if isinstance(region, list) and len(region) == 4 and all(isinstance(v, (int, float)) for v in region):
        ox, oy, w_pt, h_pt = region
    else:
        d = displays.get(frame.meta.get("display"))
        if not d:
            return None
        try:
            ox, oy = float(d["origin"][0]), float(d["origin"][1])
            w_pt, h_pt = float(d["width_pt"]), float(d["height_pt"])
        except (KeyError, IndexError, TypeError, ValueError):
            return None
    if not (w_pt > 0 and h_pt > 0):
        return None
    lx, ly = gx - ox, gy - oy
    if not (0 <= lx < w_pt and 0 <= ly < h_pt):
        return None
    return int(lx * frame.width / w_pt), int(ly * frame.height / h_pt)
