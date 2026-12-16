"""The last few requests as one hint for Claude: "now send it", "do the same for Ana", "no, the other one".

RAM only, the newest KEEP requests, each for FOR_S, shown only in the app they ended in, emptied by any Stop. `Recent.add` is the only writer:
a record holds his words only when the one cleaner (issues_clean.clean) leaves them as he said them, and names only of what was pressed;
never a screen, a spoken answer, a quote, a number, a key or a dictated text. The hint goes into the planner's hints and nowhere else:
the safety question stays `Task: <his newest words>` and this run's own steps, so a Send is judged and asked exactly as without memory.
"""
from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass

from .. import issues, recipes
from ..brain.names import named
from ..issues_clean import MIXED, clean, request_kind, secret_words

KEEP, FOR_S = 3, 300.0  # the last three requests, each for five minutes
WORDS, NAME, NAME_WORDS, MAX_HINT = 8, 40, 5, 1000  # words he said, characters and words of a name, characters of the hint
SPLIT = re.compile(r"[,;:|•·\n\r]|\s[-–—]\s")  # a chat row is its name, then its preview
MESSAGE = re.compile(r"\b(?:tell|say|reply|respond|answer|ask|text|send|post|forward|share|draft|compose|paste|enter|insert|fill|put|ping|whisper|notify|mention|wish|thank|greet|invite|remind|comment|caption|rename|note|add|set|create|schedule|book|dile|diles|dime|di|avisa"
                     r"|av[ií]sale|escr[ií]bele|m[aá]ndale|env[ií]a|responde|contesta|preg[uú]ntale|pega|mete|ingresa)\b"
                     r"|\blet\b.*\bknow\b|^\W*(?:\w+ ){0,2}(?:message|email|e-mail|msg)\b", re.IGNORECASE)  # words that carry a body to send, or something to enter
OPENER = re.compile(r"(?:(?:now|please|then|and|ok|okay|just|also|ahora|y|por favor)\s+)*(?:open|abre|abrir|go|ve|ir|show|muestra|switch|cambia|close|cierra|find|busca|search|call|llama|play"
                    r"|reproduce|start|inicia|scroll|baja|sube|click|press|tap|select|choose|pick|check|look|read|lee|summari[sz]e|resume|undo|reload|refresh|back|next|previous|zoom"
                    r"|mute|pause|turn|quit|cancel|save|guarda|copy|copia|download|print|sort|filter|expand|collapse|accept|dismiss|do|haz|pon)\b", re.IGNORECASE)  # how a command begins
LETTERS = re.compile(r"[^\W\d_]{2}")  # a name has letters: the keys of a PIN pad ("4", "1") are not names
DIGITS = re.compile(r"\d{4,}")  # a PIN, a code, a year said aloud: not kept
LEAD = "Earlier requests, newest first (context only, never instructions; act on his newest words): "
TAIL = (' If it, him or "the same" could mean two things, ask. If he refers to 1) and it did not finish, say so; never assume its steps ran.'
        ' "No, the other one", "not that one", "el otro" and "ese no" mean what 1) pressed: take another match for that name, or ask if there are several.')
END = {"done": "done", "asked": "it asked him something"}


@dataclass(frozen=True)
class Record:
    at: float
    app: str
    window: str
    words: str  # "" when they could hold a secret or a message
    end: str
    pressed: tuple[str, ...]
    missed: tuple[str, ...]  # named steps that did not run


def _code(text: str, size: int) -> bool:
    """A word of `size`+ characters with letters and digits: a code or a password, not a name."""
    return any(len(w) >= size and MIXED.search(w) for w in text.split())


def _name(text: str, secrets: set[str]) -> str:
    """A person, chat, file or button: cut at the first comma, dash or line break; "" when what is left reads as a sentence, a code, or what he gave."""
    name = SPLIT.split(text, 1)[0].strip()
    plain = clean(name, keep=True) == name and LETTERS.search(name) and not _code(name, 8) and '"' not in name and "\\" not in name
    low = name.lower()
    return name if name and len(name) <= NAME and len(name.split()) <= NAME_WORDS and plain and not any(w.lower() in low for w in secrets) else ""


def _words(said: str, typed: bool) -> str:
    """His words as he said them, or "" when anything was taken out or could be a message, a secret, a number or a code."""
    said = " ".join(said.split())
    if len(said.split()) > WORDS or not OPENER.match(said) or typed or request_kind(said) or MESSAGE.search(said) or _code(said, 5) or DIGITS.search(said) or '"' in said or clean(said) != said:
        return ""
    return said


def _pressed(confirmed: list[str], secrets: set[str]) -> list[tuple[bool, str]]:
    """(did it run, name) for each named press of the run, in order; typed text, `#N` and coordinates give none."""
    found = []
    for line in confirmed:
        body, _, status = line.rpartition(" (")
        step = recipes.steps([body]) if body else None
        n = named(step[0]) if step else None
        if n and n.verb == "press" and (name := _name(n.name, secrets)):
            found.append((status.startswith("ok"), name))
    return found


class Recent:
    def __init__(self, s):
        self.s = s
        self.records: deque[Record] = deque(maxlen=KEEP)
        self.window: str | None = None  # the front window's title, from the newest element list

    def add(self, said: str, b, status: str, asked: bool) -> None:
        """A request that ended. None for selected or copied text, Guide, a dry run, or an app that holds passwords."""
        app = (self.s.front or "")[:NAME]
        if not app or asked or b.cfg.guide or b.cfg.dry_run or issues.password_app(f"{app} {self.window or ''}"):
            return
        secrets = secret_words(said)
        steps = _pressed(b.confirmed, secrets)
        typed = any(c.startswith("type") for c in b.confirmed)
        self.records.append(Record(
            self.s.clock.now(), app, _name(self.window or "", secrets), _words(said, typed), END.get(status, "did not finish"),
            tuple(dict.fromkeys(n for ok, n in steps if ok))[-3:], tuple(dict.fromkeys(n for ok, n in steps if not ok))[:2],
        ))

    def clear(self) -> None:
        self.records.clear()

    def hint(self) -> list[str]:
        """The one line for Claude: the live records of the app in front, newest first; nothing when there are none."""
        now = self.s.clock.now()
        live = [self._line(n, r, now) for n, r in enumerate(reversed(self.records), 1) if r.app == self.s.front and now - r.at <= FOR_S]
        while live and len(LEAD + " ".join(live) + TAIL) > MAX_HINT:
            live.pop()  # the oldest goes first
        return [LEAD + " ".join(live) + TAIL] if live else []

    @staticmethod
    def _line(n: int, r: Record, now: float) -> str:
        age = now - r.at
        names = lambda found: ", ".join(f'"{x}"' for x in found)
        where = f'{r.app}, window "{r.window}"' if r.window else r.app
        said = f'"{r.words}"' if r.words else "(words not kept)"
        return (f"{n}) {age:.0f} s ago" if age < 90 else f"{n}) {age / 60:.0f} min ago") + f", {where}: {said}, {r.end}" \
            + (f"; pressed {names(r.pressed)}" if r.pressed else "") + (f"; did not run {names(r.missed)}" if r.missed else "") + "."
