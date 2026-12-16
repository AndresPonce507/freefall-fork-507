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

from . import apps, edit, quick, steer
from .act.keys import parse_combo
from .commands import MAX_TYPE_CHARS, quote
from .framepoint import pointer_in_frame  # noqa: F401  (asked here by the session and the tests)
from .textfold import fold

REPEAT_WINDOW_S = 15.0
NOTCH_PX = 240  # one scroll notch: 6 lines of 40 px in screenshot space, about a fifth of a browser page (5 lines moved 122 points, measured)
DEFAULT_NOTCHES, MAX_NOTCHES = 4, 30  # four are about two thirds of a page
MAX_OPEN_CHARS = 60

# Words that make a phrase a task for the model rather than an instant command.
_TASKY = re.compile(r"\b(and|then|in|into|on|onto|to|with|for|from|at|about|after|before|until|so|that|which|if)\b|[,;:!?]", re.I)
_ARTICLE = re.compile(r"^(a|an|the|my|some|this|that|new)\b", re.I)
_MARKS = {"comma": ",", "period": ".", "question mark": "?", "exclamation mark": "!", "exclamation point": "!"}
_SPOKEN_MARK = re.compile(rf"\s*\b({'|'.join(_MARKS)})\b", re.I)
_LINE_BREAK = re.compile(r"\bnew\s*(?:line|paragraph)\b", re.I)
_NOISE = re.compile(r"\b(?:um+|uh+|er+|erm|hmm+|eh|type|press|click|enter|return)\b|\beste\s*$", re.I)  # words that are not text; "este" only as the last one
_HESITATION = re.compile(r"^(?:(?:um+|uh+|er+|erm|hmm+|eh)[,\s]+)+", re.I)  # "um" right after the verb: not his words
_NOT_TEXT = re.compile(r"(?:me|us|him|her|them|it|something|anything|up|down|out|back|code|tests?|docs?|documentation|you|your|his|their|our|here|there|soon|again)\b", re.I)  # "write me a poem": a task, not text
_TYPED_TASKY = re.compile(r"\b(?:and|then|so\s+that|which|if)\b|[;:]|\b(?:in|into|on|onto|inside)\s+(?:the|this|my)\s+(?:box|field|chat|bar|search)\b", re.I)  # typed text: a clause, a step after it, or a place
# "write hello to Ana", "write to mom that ...", "write Ana a message": for a person, so it is no text to type here
_TO_SOMEBODY = re.compile(r"^(?i:to|a|para)\s|\b(?i:to|for|a|para)\s+(?:(?i:my|mi)\s+)?(?:[^\W\d_a-z]\w+(?:\s+[^\W\d_a-z]\w+)?|(?i:mom|mum|dad|mam[aá]|pap[aá]|boss|jef[ea]|wife|husband|espos[oa]))\s*[.!]?$"
                           r"|\b(?i:an?|un|una)\s+(?:\w+\s+)?(?i:message|e-?mail|reply|note|text|mensaje|correo|respuesta|nota)\b")
_CANCEL = re.compile(r"(?:\b(?:scratch|strike)\s+that|\bborra\s+eso|(?:^|,)\s*(?:never\s+mind|forget\s+it|olv[ií]dalo))\W*$", re.I)  # "hello scratch that": he takes it back
_MARK = re.compile(r"[,\s]*\b(?:no,?\s+wait|no,?\s+i\s+meant?|correction|scratch\s+that|no,?\s+digo|quise\s+decir|no,?\s+perd[oó]n)\b[,\s]*", re.I)  # a fix he says mid-dictation
_WEAK = re.compile(r"\b(?:sorry|actually|oops|perd[oó]n|o\s+sea|wait)\b|\S\s+no\b", re.I)  # words that may mean a fix: only Claude can tell
_KINDS = {  # words a one-word fix may swap: a weekday, a month, a number, a time (accents folded)
    "day": re.compile(r"(?:mon|tues|wednes|thurs|fri|satur|sun)day|lunes|martes|miercoles|jueves|viernes|sabado|domingo"),
    "month": re.compile(r"january|february|march|april|june|july|august|september|october|november|december|enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre"),
    "number": re.compile(r"\d+"),
    "time": re.compile(r"\d{1,2}(?::\d\d)?(?:am|pm)|\d{1,2}:\d\d"),
}
_OPEN_NAME = re.compile(r"^[\w .'&+~/-]+$")
_GO = re.compile(r"^(?:go|navigate)\s+to\s+(.+)$", re.I)
# A web address he names: labels and a known ending; "dot" between words is ".". A browser by its spoken name.
ENDINGS = "com|org|net|io|ai|co|dev|app|gov|edu|tv|me|info|pa|es|uk|mx|de|fr|br|ar|cl|pe"
BROWSERS = {"chrome": "Google Chrome", "google chrome": "Google Chrome", "safari": "Safari", "firefox": "Firefox", "arc": "Arc",
            "edge": "Microsoft Edge", "brave": "Brave Browser", "opera": "Opera"}
_DOT = re.compile(rf"\s+dot\s+(?=(?:{ENDINGS})\b)", re.I)
_SPOKEN_HOST = re.compile(  # "open chat gpt dot com": the words before "dot" are one name
    rf"^((?:(?:go|navigate)\s+to\s+|open\s+|take\s+me\s+to\s+|visit\s+)?)(?!(?:the|a|an|my|this|go|navigate|open|take|visit)\b)([a-z0-9]+\s+[a-z0-9]+)(?=\s+dot\s+(?:{ENDINGS})\b)", re.I)
_VISIT = re.compile(
    rf"^(?:(?:go|navigate)\s+to\s+|open\s+|take\s+me\s+to\s+|visit\s+)?(?:https?://)?((?:[a-z0-9-]+\.)+(?:{ENDINGS})(?:/[\w.~+-]*)*)"
    rf"(?:\s+(?:on|in|with|using)\s+(?:the\s+)?({'|'.join(BROWSERS)})(?:\s+browser)?)?$", re.I)
# Everyday sites, by the name people say. One table: add a row, not a phrase.
SITES = {
    "gmail": "https://mail.google.com", "google": "https://www.google.com",
    "google docs": "https://docs.google.com", "google drive": "https://drive.google.com",
    "google sheets": "https://docs.google.com/spreadsheets", "google slides": "https://docs.google.com/presentation",
    "google calendar": "https://calendar.google.com", "google maps": "https://maps.google.com",
    "bloomberg": "https://www.bloomberg.com", "cnn": "https://www.cnn.com", "bbc": "https://www.bbc.com", "espn": "https://www.espn.com",
    "reuters": "https://www.reuters.com", "npr": "https://www.npr.org", "new york times": "https://www.nytimes.com",
    "washington post": "https://www.washingtonpost.com", "wall street journal": "https://www.wsj.com", "guardian": "https://www.theguardian.com",
    "google translate": "https://translate.google.com", "youtube": "https://www.youtube.com",
    "whatsapp web": "https://web.whatsapp.com", "slack web": "https://app.slack.com",
    "facebook": "https://www.facebook.com", "instagram": "https://www.instagram.com",
    "linkedin": "https://www.linkedin.com", "github": "https://github.com", "netflix": "https://www.netflix.com",
    "amazon": "https://www.amazon.com", "wikipedia": "https://www.wikipedia.org", "reddit": "https://www.reddit.com",
}
# Words that mean nothing before or after a request: the one list instant, reflex and early share.
FILLERS = ("ok", "okay", "so", "um", "uh", "hey", "now", "please", "freefall", "good", "great", "perfect", "nice", "can you", "could you", "would you", "i need you to", "i want you to", "oye", "pues", "puedes", "por favor")
FILLER = "|".join(FILLERS)
_LEADING = re.compile(rf"^(?:(?:{FILLER})[,\s]+)+", re.I)
_SCROLL = re.compile(
    r"^scroll\s*(?:(up|down)\s*)?(?:(?:by\s+)?(\d{1,3})(?:\s+(?:times|notches|steps|lines))?|(a\s+(?:(?:little|tiny)\s+)?bit|a\s+little|a\s+lot|more))?(?:\s+(?:higher|lower|further))?$",
    re.I,
)
_SCROLL_ES = re.compile(r"^(baja|bajar|sube|subir)(?:\s+(?:la\s+pagina|(un\s+poquito|un\s+poco|poquito|poco)|(mucho|bastante)))?(?:\s+mas)?$")
_TAB = re.compile(r"^(?:(?:go|switch)\s+to\s+)?(?:the\s+|la\s+)?(?:(next|previous|prev|siguiente|anterior)\s+(?:tab|pestana)|(?:tab|pestana)\s+(siguiente|anterior))$", re.I)
_LAST_TAB = re.compile(r"^(?:(?:go|switch)\s+to\s+)?(?:the\s+)?(?:last\s+tab|ultima\s+pestana)$")
_ZOOM = re.compile(r"^(?:zoom\s+(in|out)(?:\s+a\s+(?:little\s+)?bit|\s+a\s+little)?|(acerca(?:te|lo)?)|aleja(?:te|lo)?)$", re.I)
_CLICK = re.compile(
    r"^(?:(double[\s-]?click|right[\s-]?click|click)(?:\s+(?:here|there|it|that))?"
    r"|(?:haz\s+)?(doble\s+)?cli(?:c|ck)(\s+derecho)?(?:\s+(?:aqui|ahi|alli|en\s+(?:eso|esto|aqui|ahi)))?)$", re.I)
_WAY = r"(?:scroll\s+(up|down)\s+)?"
_SMALL = r"(?:(?:a\s+)?(?:(?:little|tiny|wee)(?:\s+bit)?|bit))"
_REPEAT = re.compile(
    rf"^{_WAY}(?:(again|once\s+more|one\s+more\s+time|same\s+again|(?:the\s+)?same(?:\s+amount)?|scroll\s+more)"
    rf"|((?:just\s+)?{_SMALL}\s+more|just\s+a\s+(?:little|bit)|un\s+po(?:co|quito)(?:\s+mas)?)"
    rf"|(more|faster|m\u00e1s|mas)"
    rf"|((?:just\s+)?{_SMALL}\s+less|less|slower|menos))$",
    re.I,
)
_KEEP = re.compile(
    r"^(?:keep\s+(?:on\s+)?(?:scrolling(?:\s+(up|down))?|going|doing\s+it)|sigue\s+(bajando|subiendo))"
    r"(?:\s+(?P<slow>slowly|despacio))?(?:\s+the\s+same(?:\s+amount)?)?(?:\s+until\s+i\s+(?:stop|say\s+stop))?$",
    re.I,
)
_SIGN = {"down": 1, "bajando": 1, "up": -1, "subiendo": -1}
_SELECTS = {"select": "select {}", "selectlast": "select last {}", "readback": "readback"}  # the Mac picks the text in his field (`last`: the piece at its end) or reads it aloud
_SCALES = (1.0, 0.5, 1.5, 0.5)  # the _REPEAT groups after the direction: the same, a little more, more, less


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
    if not (site := _VISIT.match(_DOT.sub(".", _SPOKEN_HOST.sub(lambda m: m[1] + m[2].replace(" ", ""), s)))):
        return None
    host, _, path = site[1].partition("/")
    url = f"https://{host.lower()}" + (f"/{path}" if path else "")
    return Intent("open", text=BROWSERS[site[2].lower()], then=url) if site[2] else Intent("open", text=url)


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


def _repair(body: str) -> str | None:
    """What he meant after one fix he said mid-dictation ("see you Friday no wait Saturday" -> "see you Saturday"); None: only Claude can tell."""
    marks = list(_MARK.finditer(body))
    if len(marks) > 1:
        return None
    if not marks:
        return None if _WEAK.search(body) else body
    m = marks[0]
    before, after = body[: m.start()], body[m.end() :]
    if _WEAK.search(before + " " + after):
        return None
    b, a = before.split(), after.split()
    if not b:  # nothing to fix: typed as said
        return body
    if not a or _NOT_TEXT.match(after.lstrip()):  # "no I meant it" is emphasis, not a fix
        return None
    if (i := next((k for k in range(len(b) - 1, -1, -1) if _key(b[k]) == _key(a[0])), None)) is not None:
        return " ".join(b[:i] + a)  # his fix starts again from the last time he said its first word
    if len(a) == 1 and (kind := _kind(a[0])) and kind == _kind(b[-1]):
        return " ".join(b[:-1] + a)  # a one-word fix replaces the last word, only a day for a day, a number for a number
    return None


def _key(word: str) -> str:
    return fold(word).lower().strip(".,;:!?\"'")


def _kind(word: str) -> str | None:
    w = _key(word)
    return next((k for k, r in _KINDS.items() if r.fullmatch(w)), None)


def _typed(rest: str) -> Intent | None:
    q = _quoted(rest)
    if q is not None:
        body = q
    else:
        # Unquoted: literal text only when it does not read like a task
        # ("type a reply to Anna" goes to the model; quote it to type it).
        body = _HESITATION.sub("", rest)
        if _CANCEL.search(body):
            return Intent("type", text="")
        body = _repair(body)
        if body is None or not body or _ARTICLE.match(body) or _NOT_TEXT.match(body) or _TYPED_TASKY.search(body) or _TO_SOMEBODY.search(body) or _LINE_BREAK.search(body) or _NOISE.search(body):
            return None
        body = _SPOKEN_MARK.sub(lambda m: _MARKS[m[1].lower()], body)
    if not body or len(body) > MAX_TYPE_CHARS or "\n" in body or not body.isprintable():
        return None
    return Intent("type", text=body)


def _quick(a: _Said) -> Intent | None:
    keys = quick.row(a.low, a.app, a.menu, a.listed)
    return Intent("press", keys=keys) if keys else None


def _search(a: _Said) -> Intent | None:
    if a.low in SITES and a.low.startswith("google "):
        return Intent("open", text=SITES[a.low])
    url = quick.search(a.s, a.app)
    return Intent("open", text=url) if url else None


def _visit_said(a: _Said) -> Intent | None:
    return _visit(a.s)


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


def _scroll_es(a: _Said) -> Intent | None:
    m = _SCROLL_ES.match(a.low)
    if not m:
        return None
    sign = 1 if m[1].startswith("baj") else -1
    return Intent("scroll", dy=sign * (1 if m[2] else 8 if m[3] else DEFAULT_NOTCHES) * NOTCH_PX)


def _scroll(a: _Said) -> Intent | None:
    m = _SCROLL.match(a.low)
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
    return Intent("scroll", dy=sign * notches * NOTCH_PX)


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


def _repeat(a: _Said) -> Intent | None:
    return _again(a.low, a.last_scroll, a.now)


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
        return _typed(rest)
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
    return _KEEP.match(_clean(text)) is not None


def _again(low: str, last_scroll, now) -> Intent | None:
    """The scroll words that need the last scroll: again, more, less, keep scrolling. Within 15 s of it, but "keep scrolling down" needs none."""
    last = last_scroll[1:] if last_scroll and now is not None and 0 <= now - last_scroll[0] <= REPEAT_WINDOW_S and any(last_scroll[1:]) else None
    if m := _KEEP.match(low):
        sign = _SIGN.get((m[1] or m[2] or "").lower())
        slow = 0.5 if m["slow"] else 1.0  # slowly: half the step
        if sign:
            return Intent("repeat", dy=sign * (abs(last[1]) if last and last[1] else NOTCH_PX), scale=slow)
        return Intent("repeat", dx=last[0], dy=last[1], scale=slow) if last else None
    if last and (s := steer.steer(low, last, NOTCH_PX)):
        return Intent("repeat", dx=s[0], dy=s[1], scale=s[2])
    m = _REPEAT.match(low)
    if m and m[1] and m[3] and not last:  # "scroll down a little more" with no scroll before it: a small one
        return Intent("scroll", dy=_SIGN[m[1].lower()] * NOTCH_PX)
    if not (m and last):
        return None
    dx, dy = last
    if sign := _SIGN.get((m[1] or "").lower()):
        dx, dy = 0, sign * abs(dy or dx)
    scale = min(1.0, NOTCH_PX / max(abs(dx), abs(dy))) if m[3] else next(k for g, k in zip(m.groups()[1:], _SCALES) if g)  # "a little more": the same small step, one notch at most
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
