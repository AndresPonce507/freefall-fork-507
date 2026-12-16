"""What he says, and what happens (design note r2/wiring.md): the small pieces. `ears.py` holds the utterances.

Words arrive as they are spoken. Before they are settled only harmless steps may run: a scroll, a
focus, a press of a tab, `open` of an ordinary app. Never typing, Return or a button. Everything
else waits for the final text.
"""
from __future__ import annotations

import contextlib
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, replace
from math import copysign

from .. import instant, reflex
from ..brain.prompt import system_prompt
from ..commands import Command, element_name, parse_line, quote
from ..config import split_spec
from ..elements import ElementTable
from ..providers import get_provider
from ..providers.base import ProviderError
from ..safety.offline import offline_verdict
from ..types import Frame
from .dispatch import scripted
from .early import FirstAnswer, PinnedTable, Started, words
from .resume import kind

QUICK_S = 0.25  # a tab, a zoom or a first scroll step: a partial this long unchanged counts as said
SETTLE_S = 0.55  # anything else: the real ear sends a word about every 0.25 s, one gap in ten over 0.48 s
JOIN_S = 3.0  # words after a pause this short belong to the request before
PUMP_S = 0.05  # how often two early answers are compared
PUMP_END_S = 10.0  # a pump with no new word for this long ends
BUTTON_WAIT_S = 2.0  # a later clause waits this long for its button to appear
MAX_MENU = 400
QUIET = frozenset({"scroll", "el_focus", "el_press", "open", "press"})
QUIET_KEYS = frozenset({("control", "tab"), ("control", "shift", "tab"), ("cmd", "="), ("cmd", "-")})
STOP = frozenset({
    "stop", "cancel", "wait", "never mind", "nevermind", "hold on", "hang on", "no", "para", "cancela", "espera", "alto", "basta", "detente",
    "dejalo", "parate", "esperate", "enough", "that s enough", "forget it", "not that", "hold it", "stop it", "stop doing that", "wait a second",
    "wait a minute", "wait a moment", "don t send", "don t send it", "no lo mandes", "no lo envies", "ya basta", "ya para", "cancela eso", "para eso",
    "un momento", "espera un momento", "espera un segundo", "don t do that", "no lo hagas", "no sigas",
})  # whole phrases as the ear writes them (no accents, "don't" is "don t"); the app's twin is UtteranceText.stops
HELD = frozenset({"hold on", "hang on", "hold it", "forget it", "not that", "enough", "that s enough", "don t send", "don t send it", "un momento", "dejalo"})  # may begin a sentence of his own: only the finished sentence stops
PARTIAL_STOP = STOP - HELD  # half heard they stop a task; "para" alone may be "for", but a request that begins with it replaces the task anyway
NO_WORDS = frozenset({
    "no", "cancel", "wait", "hold on", "hang on", "don t", "cancela", "espera", "wait a second", "wait a minute", "wait a moment", "hold it", "not that",
    "don t send", "don t send it", "no lo mandes", "no lo envies", "un momento", "espera un momento", "espera un segundo", "esperate", "cancela eso", "don t do that", "no lo hagas",
})  # alone, while a question waits: they answer it No
FIX_S = 6.0  # a correction after a task ended this recently still goes on with it
ANSWER_S = 30.0  # a yes to Claude's own question still answers it this long after it asked
STOP_LEAD = frozenset({"okay", "ok", "please", "um", "uh", "hey", "oh", "freefall", "eh", "este", "pues", "bueno", "o", "sea", "ya"})
STOP_TAIL = frozenset({"that", "it", "now", "please", "right", "everything", "this", "ya", "por", "favor", "eso", "esto", "doing", "freefall", "yet", "ahora"})
NOISE_WORDS = frozenset({
    "um", "uh", "uhm", "hmm", "hm", "mm", "mhm", "eh", "ah", "oh", "este", "okay", "ok", "yeah", "yes", "yep", "yup", "sure", "si", "vale", "dale", "claro",
    "bueno", "pues", "perfect", "nice", "good", "great", "cool", "thanks", "thank", "you", "very", "much", "gracias", "muchas", "hello", "hi", "hola",
    "hey", "freefall", "testing", "test",
})
COUNTING = frozenset({"one", "two", "three", "1", "2", "3"})  # noise only beside "testing": alone they may answer a question


def _fold(text: str) -> str:
    """"Déjalo" -> "dejalo": no case, no accents."""
    return "".join(c for c in unicodedata.normalize("NFD", text.lower()) if not unicodedata.combining(c))


DONT = frozenset(map(_fold, {"no", "nope", "nah", "stop", "cancel", "wait", "hold", "hang", "don", "not", "never", "abort", "espera", "para", "pare", "cancela", "cancelar", "alto", "basta", "detente", "nunca", "jamás", "ni", "ninguna", "nel", "espérate", "cancélalo", "negative", "forget", "scratch", "undo", "oops", "whoa", "wrong", "leave", "esperate", "didn", "shouldn", "wouldn", "won", "enough", "déjalo", "párate", "momento"}))
PRESSY = re.compile(rf"(?:{reflex.PRESS_VERBS}|{reflex.NAV_VERBS})\s", re.IGNORECASE)
LIVE = object()  # `ears._screen()`: the element list as it is now
CLIENT_WORDS = {
    "open_not_found": "no app or folder by that name",
    "off_target_app": "this session only acts in its target app",
    "stale_target": "the screen changed; try again",
    "no_effect": "the page did not move",
    "mode_unavailable": "that mode is not available",
    "guide_mode": 'Guide mode never acts, and "show me" only points: leave Guide mode or drop "show me" to run it',
}
TOOK_TOO_LONG = "it took longer than allowed, so I stopped"
ENDED = {
    "timeout": TOOK_TOO_LONG,
    "max_turns": "I used every step I had and it was still not finished",
    "unverified": "I did the steps but cannot tell that it worked",
}


# ------------------------------------------------------------------ what is harmless
@dataclass(frozen=True)
class Screen:
    width: int
    height: int
    table: ElementTable | None = None
    menu: Sequence[dict] = ()
    app: str | None = None
    pointer: tuple[int, int] | None = None
    last_scroll: tuple | None = None
    now: float | None = None


def harmless(line: str, screen: Screen) -> bool:
    """True when the guard on the Mac allows the line and it is a scroll, a focus, a tab, or `open` of an ordinary app."""
    if "\n" in line or "\r" in line or (line.startswith("open ") and "://" in line):  # an address may still be growing
        return False
    cmd = parse_line(line, width=screen.width, height=screen.height, elements=screen.table)
    if not isinstance(cmd, Command) or cmd.verb not in QUIET:
        return False
    if cmd.verb == "el_press" and cmd.args["element"].get("role") != "AXTab":
        return False
    if cmd.verb == "press" and tuple(cmd.args["keys"]) not in QUIET_KEYS:
        return False
    return offline_verdict(cmd, app=screen.app, table=screen.table, after=None, menu=screen.menu).action == "allow"


@dataclass(frozen=True)
class Step:
    lines: tuple[str, ...]
    early: bool  # every line is harmless, and a reflex is marked early
    why: str = ""  # an instant command that cannot run here, in plain words
    kind: str = ""  # "scroll", "quick" (a tab or a zoom): these may start after QUICK_S
    dy: int = 0  # a scroll: the whole way
    first: tuple[str, ...] = ()  # a scroll longer than one notch: the one notch that goes at once


def _only_stop_words(found: list[str]) -> str:
    """"no, um, stop" -> "stop", "no wait a second" -> "no": a phrase of nothing but stop words, or "" when another word is in it."""
    rest, items, i = [w for w in found if w not in STOP_LEAD], [], 0
    while i < len(rest):
        n = next((n for n in (4, 3, 2, 1) if " ".join(rest[i : i + n]) in STOP), 0)
        if not n:
            return ""
        phrase = " ".join(rest[i : i + n])
        if not items or items[-1] != phrase:
            items.append(phrase)
        i += n
    return "" if not items else items[0] if len(items) == 1 else "no" if NO_WORDS.issuperset(items) else "stop"


def stop_words(text: str) -> str:
    """"okay stop that" -> "stop", "stop stop" -> "stop", "no, stop" -> "stop", "not that" -> "not that": what a stop word is judged on."""
    said = words(_fold(text))
    found = [w for w, before in zip(said, (None, *said)) if w != before]
    while found and found[0] in STOP_LEAD:
        found.pop(0)
    hit = _only_stop_words(found)  # "forget it" and "not that" end in a word that is also a tail
    while not hit and found and found[-1] in STOP_TAIL:
        found.pop()
        hit = _only_stop_words(found)
    return hit or " ".join(found)


def says_dont(text: str) -> bool:
    """"no, stop", "wait wait", "hold on", "actually no", "no lo mandes": a don't word among his first words."""
    return not DONT.isdisjoint(stop_words(text).split()[:6])


def noise(text: str) -> bool:
    """"um", "okay", "thank you", "gracias Freefall": nothing for Claude to do and nothing that stops a task."""
    heard = re.findall(r"\w+", _fold(text))
    if {"testing", "test"}.intersection(heard):
        heard = [w for w in heard if w not in COUNTING]  # "testing one two three"
    return bool(heard) and NOISE_WORDS.issuperset(heard)


def aside(s, t0: float, ran_at: float | None, text: str) -> bool:
    """Words that leave what runs alone: only where or how for the command before, or noise."""
    return fragment(s, t0, ran_at, text) or noise(text)


def not_a_request(text: str) -> bool:
    """A stop or noise: Claude is not asked for it, not even early."""
    return noise(text) or stop_words(text) in STOP


def window(parts: Sequence[str], join_s: float) -> float:
    """How long after Claude's question his words may still answer it: a yes lasts ANSWER_S, other words `join_s`."""
    return ANSWER_S if noise(" ".join(parts)) else join_s


def running(s) -> bool:
    """Something a stop would end: a task (also one paused while he uses the Mac), an instant command, a question, or other programs looking."""
    return bool(s.job and not s.job.done()) or s.current is not None or bool(s.asking) or s.resume.pause is not None or s.clock.now() < s.look_until


_YES = re.compile(r"(?:yes|yeah|yep|yup|sure|s[ií]|dale|claro|vale|adelante|hazlo|confirm|approve|accept|proceed|go ahead|do it|send it|go for it|go on|carry on)\b", re.IGNORECASE)
NO_LEAD = re.compile(r"^\W*(?:(?:no|nope|nah)\b\W*)+", re.IGNORECASE)
_ONE = "one|ones|tab|window|result|link|file|email|message"
_TAIL = r"(?: \w+)?"
_FIX = re.compile(
    rf"(?:(?:no|nope|nah) )*(?:not (?:that|this|the|those|these) (?:{_ONE}){_TAIL}"
    rf"|(?:(?:the|that|this) )?(?:first|second|third|fourth|fifth|last|next|previous|top|bottom|left|right|other|another|different) (?:{_ONE}){_TAIL}"
    r"|i (?:meant|mean|said)(?: \w+){1,5}"
    rf"|(?:el|la|los|las) (?:otro|otra|otros|otras|primer[oa]|segund[oa]|tercer[oa]|[uú]ltim[oa]|siguiente|anterior){_TAIL}"
    r"|(?:quise|quer[ií]a) decir(?: \w+){1,5})"
)


def corrects(text: str) -> bool:
    """"no, the other one", "not that one", "I meant Chrome": he fixes what Claude is doing and does not start something new."""
    said = words(text)
    return not {"stop", "para"} & set(said) and _FIX.fullmatch(" ".join(said)) is not None


def is_request(text: str) -> bool:
    """A command of its own: not a yes, a filler or a half sentence."""
    body = instant.without_fillers(text.strip()).strip(" .,!?¡¿")
    if not body or _YES.match(body) or kind(body) or _CUT_SHORT.search(body) or corrects(body):
        return False
    return len(words(body)) >= 3 or bool(instant.match(body) or PRESSY.match(body))


def small_scroll(intent: instant.Intent, screen: Screen) -> tuple[str, ...]:
    """One notch of a longer scroll: it starts at once, and the rest follows once the words are settled."""
    if abs(intent.dy) <= instant.NOTCH_PX:
        return ()
    one = replace(intent, dy=int(copysign(instant.NOTCH_PX, intent.dy)))
    return tuple(instant.plan(one, screen.width, screen.height, screen.pointer))


def step(clause: str, screen: Screen) -> Step | None:
    """What the Mac can do for these words alone: an instant command, a button it can find, or nothing."""
    found = reflex.find(
        clause, table=screen.table, menu=screen.menu, size=(screen.width, screen.height),
        pointer=screen.pointer, last_scroll=screen.last_scroll, now=screen.now, app=screen.app,
    )
    if found is None:
        return None
    quiet = found.early and all(harmless(line, screen) for line in found.lines) and not instant.keeps(clause)  # "keep scrolling" waits for the final text
    intent = instant.match(clause, last_scroll=screen.last_scroll, now=screen.now) if found.kind == "instant" else None
    if intent is not None and intent.kind == "scroll" and not intent.dx and found.lines:
        return Step(found.lines, quiet, kind="scroll", dy=intent.dy, first=small_scroll(intent, screen))
    quick = intent is not None and intent.kind == "press" and tuple(intent.keys) in QUIET_KEYS
    return Step(found.lines, quiet, found.why, kind="quick" if quick else "")


# ------------------------------------------------------------------ what the client sends
def app_name(value) -> str | None:
    return value.strip()[:100] if isinstance(value, str) and value.isprintable() and value.strip() else None


def menu_items(data: dict) -> tuple[str | None, list[dict]]:
    """An `ax.menu` payload: the app and its well-formed items."""
    items = data.get("items")
    if not isinstance(items, list) or len(items) > MAX_MENU:
        raise ValueError("invalid menu")
    ok = [i for i in items if isinstance(i, dict) and isinstance(i.get("enabled"), bool)
          and isinstance(i.get("keys", ""), str) and isinstance(i.get("path"), list) and i["path"]
          and all(isinstance(p, str) for p in i["path"])]
    return app_name(data.get("app")), ok


# ------------------------------------------------------------------ why it did not finish
@dataclass(frozen=True)
class Problem:
    code: str
    words: str


def plain(text: str) -> str:
    """"ProviderError: Claude is not signed in." -> "Claude is not signed in."."""
    return re.sub(r"^\w*(?:Error|Exception): ", "", text).strip()


def unfinished(title: str, why: str) -> str:
    return f"“{title[:80]}” did not finish: {why}"[:300]


def explain(exc: Exception, title: str = "") -> Problem:
    if isinstance(exc, TimeoutError):
        return Problem("timeout", unfinished(title, TOOK_TOO_LONG))
    if isinstance(exc, instant.InstantError):
        return Problem("instant", str(exc))
    if isinstance(exc, ProviderError):
        return Problem("task", plain(str(exc))[:300])
    return Problem("task", f"Freefall hit a problem it did not expect ({type(exc).__name__}). Try again.")


def step_failure(b) -> str | None:
    """Why the first step that did not run did not, in plain words; None when none failed."""
    bad = next((m for m in getattr(b, "timings", ()) if m.extra.get("error") or m.extra.get("verdict") == "deny"), None)
    if bad is None:
        return None
    if error := bad.extra.get("error"):
        code, _, why = error.partition(": ")
        own = code == "no_effect" and not bad.command.startswith("scroll")  # the volume or a screenshot: its own sentence, not the page's
        return why.rstrip(".") if own and why else CLIENT_WORDS.get(code.split(":")[0], error)
    if b.cfg.guide:
        return CLIENT_WORDS["guide_mode"]
    return "you did not say yes" if any("not confirmed" in c for c in b.confirmed) else "blocked by the safety gate"


def not_done(result, failed: str | None, title: str) -> Problem:
    why = failed or (plain(result.error or "") if result.status == "error" else ENDED.get(result.status))
    return Problem(result.status, unfinished(title, why or result.summary or "it was stopped"))


def ran_by(b) -> list[str]:
    """The lines a brain ran: sent, and not refused."""
    return [m.command for m in getattr(b, "timings", ()) if not m.extra.get("error") and m.extra.get("verdict") != "deny"]


@dataclass
class Request:
    """The newest request Claude was given: what a pause in his sentence may join (JOIN_S)."""

    text: str
    ran: tuple[str, ...]  # lines that had already run when it began
    brain: object
    started: float
    ended: float | None = None
    status: str = ""  # how it ended: "done", "asked", ...
    joined: int = 1  # how many utterances it is made of (joins.py)
    base: str = ""  # the first of them, when there are more

    def lines(self) -> tuple[str, ...]:
        return (*self.ran, *ran_by(self.brain))


_SHOW = re.compile(r"(?:(?:just|well|like|then|and|eh|este|pues|go ahead and|i (?:want|need) you to)[,\s]+)*show me\b", re.IGNORECASE)


def show_only(text: str) -> bool:
    """His words begin with "show me" (fillers and lead-ins aside): the request points and draws, it never acts."""
    return _SHOW.match(instant.without_fillers(text.strip())) is not None


_CUT_SHORT = re.compile(r"\b(?:to|the|a|an|my|of|how|me|where|and|in|on|at|for|with)$", re.IGNORECASE)
_CONTINUES = re.compile(r"(?:to|in|on|at|for|with|of|and|all)\b", re.IGNORECASE)


def show_joins(earlier: str, asked: bool, now: str) -> bool:
    """May `now` join the request that said `earlier`? "Show me" and acting words never mix: only his answer to a
    question a "show me" asked, a "show me" cut short, or its correction goes on (the rest acts)."""
    shown = show_only(earlier)
    if show_only(now) == shown:
        return True
    return shown and (asked or _CUT_SHORT.search(earlier.strip(" .,!?")) is not None or _CONTINUES.match(now.strip()) is not None)


_SHOW_AT = re.compile(r"show me(?: where)?\s+(?!(?:how|to)\b)(.+?)(?:\s+(?:is|are))?[\s.!?]*$", re.IGNORECASE)


def point_line(text: str, screen: Screen) -> str | None:
    """"show me where the send button is" -> `point #6 "Send"` when reflex finds exactly one such control; else None."""
    said = _SHOW_AT.match(instant.without_fillers(text.strip()))
    found = said and screen.table and reflex.find(f"click {said[1]}", table=screen.table)
    if not found or found.kind != "element":
        return None
    n = int(re.search(r"#(\d+)", found.lines[0])[1])
    return f"point #{n} {quote(element_name(screen.table.elements[n]))}"


# ------------------------------------------------------------------ words that only say where or how; a sentence not finished
_NOUN = r"page|article|screen|document|site|p[aá]gina|art[ií]culo|pantalla|documento|sitio"
_ON = r"(?:on|in|at|en)(?: (?:the|this|that|my|la|el|esta|este))?"  # also what is said so far: "on", "on the"
_WHERE = rf"(?:{_ON} (?:{_NOUN})|(?:down|up|over) (?:there|here)|please|por favor|until i (?:say )?stop|hasta que (?:diga|te diga) (?:basta|para))"
_RUN = rf"{_WHERE}(?:[\s,]+{_WHERE})*"
_TRAIL = re.compile(rf"[\s,]+(?:{_RUN}(?:[\s,]+{_ON})?|{_ON})[\s.!?]*$", re.IGNORECASE)
_LEAD_IN = re.compile(r"(?:(?:okay|ok|so|um|uh|hey) )*(?:(?:i )?(?:need|want) you to|i(?: would| d)? like you to|(?:can|could|would) you|go ahead and|quiero que|necesito que|puedes|podr[ií]as|so)")


def only_where(text: str) -> bool:
    """"on the page", "a little bit", "por favor": words that say only where or how."""
    return re.fullmatch(_RUN, " ".join(re.findall(r"\w+", instant.without_fillers(text.strip()))), re.IGNORECASE) is not None


def without_where(text: str) -> str:
    """"scroll down on the page" -> "scroll down": where or how, after a scroll or a zoom, is the same command."""
    cut = _TRAIL.search(text)
    clauses = reflex.clauses(text[: cut.start()]) if cut else []
    last = instant.match(clauses[-1]) if clauses and instant.match(text) is None else None
    return text[: cut.start()] if last and (last.kind == "scroll" or tuple(last.keys) in QUIET_KEYS) else text


def instant_at(clause: str, s) -> float | None:
    """When an instant command (never a `type`) is about to run, as the Mac's clock says; else None."""
    intent = instant.match(clause, last_scroll=s.last_scroll, now=s.clock.now())
    return s.clock.now() if intent and intent.kind != "type" else None


def fragment(s, t0: float, ran_at: float | None, text: str) -> bool:
    """He says only where or how, within JOIN_S of an instant command (or while one runs: "until I stop") and with no Claude task since: it belongs to that command."""
    return s.claude_ask is None and ran_at is not None and (t0 - ran_at <= JOIN_S or bool(s.job and not s.job.done())) and only_where(text)


def kind_of(lines: Sequence[str]) -> str:
    """What a local run was, for the record: the first line's verb ("scroll", "press", "open"), never his words."""
    verb = lines[0].partition(" ")[0] if lines else ""
    return "click" if verb == "double" else verb


def merge(earlier: str, own: str) -> str:
    """His words after a pause go on from the request before; started over ("Scroll", then "Scroll down"), they replace it."""
    before = words(earlier)
    return own if words(own)[: len(before)] == before else f"{earlier} {own}"


def cut_off(text: str) -> bool:
    """Nothing but a lead-in ("I need you to", "okay so", "quiero que"): Claude could only ask back. Any other sentence goes on at once."""
    return _LEAD_IN.fullmatch(" ".join(words(instant.without_fillers(text.strip())))) is not None


def hold(text: str, now: float) -> Request:
    """An unfinished sentence waits like a request that asked him something: his next words within JOIN_S go on from it."""
    return Request(text, (), None, now, now, "asked")


async def give_up(s, req: Request) -> None:
    """Nothing came: one short sentence, and Claude is never asked."""
    if s.claude_ask is req:
        s.claude_ask = None
        await s.emit("say", text=f"I only heard “{req.text[:80]}”. Say it again.")


def remember(s, text: str, ran: Sequence[str], b) -> None:
    """A run that worked goes in the recipes when every step can be repeated (D4) and nothing ran early."""
    steps = getattr(b, "steps", None)
    if steps and not ran and not b.cfg.guide and s.front and s.mode != "dry-run" and not scripted(s.cfg.provider):
        s.recipes.learn(text, s.front, steps)


# ------------------------------------------------------------------ taking over an early answer
class Stream:
    """A provider's text as a turn `EarlyStart` can read and cancel."""

    def __init__(self, text):
        self._text = text

    def __aiter__(self):
        return self._text

    async def cancel(self) -> None:
        with contextlib.suppress(RuntimeError):  # still being read: the reader's own cancel ends it
            await self._text.aclose()


class PinnedFrame:
    """The ring, except that the first turn sees the frame the early answer was written on."""

    def __init__(self, frame: Frame, real):
        self._frame, self._real = frame, real

    def __getattr__(self, name):
        return getattr(self._real, name)

    def latest(self, n: int = 1) -> list[Frame]:
        frame, self._frame = self._frame, None
        return [frame] if frame is not None else self._real.latest(n)


def take_over(brain, first: Started) -> None:
    """`brain` answers its first turn with `first`, as written, for the list and frame it was written on."""
    brain.provider = FirstAnswer(first, brain.provider)
    if brain.elements is not None:
        brain.elements = PinnedTable(first.table, brain.elements)
    brain.ring = PinnedFrame(first.frame, brain.ring)


NOT_FOUND = "no app or folder has that name."


def told(ran: Sequence[str]) -> str:
    done = [r for r in ran if not r.endswith(NOT_FOUND)]
    miss = [r for r in ran if r.endswith(NOT_FOUND)]
    return " ".join(["Already done while he was still talking, do not repeat it: " + "; ".join(done)] * bool(done) + miss)


def unrun(title: str, why: str | None, lines: Sequence[str], end: bool = False) -> Problem | None:
    """Why lines did not run. An `open` that found no app or folder is no failure to tell him: Claude gets the request, told so.
    `end`: a scroll that kept going found the end of the page, which is how it finishes (keep.py)."""
    if end:
        return Problem("end", "")
    if why == CLIENT_WORDS["open_not_found"]:
        return Problem("missing", f"The Mac tried {lines[0]} and {NOT_FOUND}")
    return Problem("instant", f"“{title[:80]}” did not run: {why}"[:300]) if why else None


async def instant_job(s, t, intent, decider) -> None:
    """An instant command as a task of its own; a missing app or folder goes on to Claude."""
    if not await s._job(t, s.run_instant(t, intent, decider)) and s.problem and s.problem.code == "missing":
        s.job = None  # this task is over: Claude's takes its place
        await s.start(t.title, ran=(s.problem.words,))


def warm(cfg) -> None:
    """On the Claude plan, start standby processes for both first-turn prompts: when the app connects, and each time he turns Freefall on."""
    if split_spec(cfg.provider)[0] == "fake":
        return
    with contextlib.suppress(ProviderError):  # no Claude CLI: the first request says so
        start = getattr(get_provider(cfg.provider, cfg), "warm", None)
        if start:
            for named in (True, False):
                start(system_prompt(elements=True, named=named))
            start(system_prompt(elements=True, guide=True))  # a "show me" always asks with the pointing prompt
