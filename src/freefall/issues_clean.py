"""The one cleaner for everything that goes into the list of what failed (issues.py `write` applies it to every row).

Kept readable: his ordinary words, the app, the reason, a button name, sizes and times. Taken out: keys and tokens,
card and long numbers, emails, what follows "password is" and its kin, the text of a `type` line, and (in an error) any quoted text.
A request that gives a secret or dictates a message keeps only its kind, the app and the reason's code.
"""
from __future__ import annotations

import re
from typing import Any

from .redact import MARK, configured_secrets, mask, redact

GAVE, DICTATED = "he gave a secret", "he dictated text"
CAPS = {"why": 300, "asked": 200, "app": 200, "note": 300}  # cut after cleaning, so a cut never leaves half a secret
LIGHT = ("at", "build", "from", "kind", "id", "run", "screen", "before")  # the list's own fields: only keys, emails and secret phrases come out
PLAIN = ("step_failed", "refused", "no_answer", "not_shown", "nothing_listed", "slow", "he_said_so", "asked_back", "ignored_him",
         "he_corrected", "nothing_changed", "asked_again", "he_took_over", "fixed")  # their quoted words are button names: kept if short
OWN = ("refused", "no_answer", "not_shown", "slow", "nothing_listed", "nothing_changed", "asked_again", "he_took_over", "ignored_him", "stale_retry")  # the app's own words, not an echo
TYPED = re.compile(r"\b(?:type|write)\b([^\n]*)", re.IGNORECASE)  # the rest of a line from `type`: type "text", type #3 "text", type in "To" "text"
STRING = re.compile(r"""(["'])((?:(?!\1)[^\\\n]|\\.?)*)(?:\1|$)""", re.MULTILINE)  # an unclosed string runs to the line's end, so the scan never starts again
BARE = re.compile(r"[\s:]*(?:#\d+)?[\s:]*(.*)")  # type text, type #3 text
_SMART = str.maketrans("“”„‘’", "\"\"\"''")
_WORDS = ("zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty"
          "|forty|fifty|sixty|seventy|eighty|ninety|hundred|cero|uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|once|doce|trece|catorce|quince"
          "|veinte|treinta|cuarenta|cincuenta|sesenta|setenta|ochenta|noventa|cien")
_DIGITS = r"\d{7,}|\b\d(?:[ .,-]\d){6,}\b|\b\d{4}(?:[ ._-]\d{4}){2,}\b|\b\d{4}[ ._-]\d{6}[ ._-]\d{5}\b|\b\d{3}-\d{3}-\d{4}\b"
NUMBERS = re.compile(rf"{_DIGITS}|(?:\b(?:{_WORDS})\b[ ,.-]*){{4,}}", re.IGNORECASE)
_DIGITS_ONLY, _TOKEN, _NUMBER_WORDS = re.compile(_DIGITS), re.compile(r"[^\W\d_]+"), frozenset(_WORDS.split("|"))


def numbers(text: str) -> str:
    """Card and long numbers go; the pattern for numbers said in words is slow, so it runs only when the text has four such words at all."""
    said = sum(map(_NUMBER_WORDS.__contains__, _TOKEN.findall(text.lower()))) >= 4
    return (NUMBERS if said else _DIGITS_ONLY).sub("…", text)


_KEY = r"(?:api|access|private|secret|license|master|recovery|ssh)[ _-]key"
_TRIGGER = (rf"(?:passwords?|passcode|passphrase|pin|codes?|otp|secrets?|tokens?|cvv|cvc|ssn|{_KEY}|contrase[ñn]as?|claves?|c[oó]digos?|tarjeta|card(?: number)?"
            r"|n[uú]mero de tarjeta)")
SECRET = re.compile(rf"\b{_TRIGGER}\b(?:\W+(?:\w+\W+){{0,8}}?\b(?:is|es)\b|\s*[:=])\s*[\"'“‘]?(?P<rest>[^\"'”’)\];\n]*)", re.IGNORECASE)  # he is giving one
_STATE = re.compile(r"empty|blank|missing|required|disabled|hidden|read-?only|not|invalid|wrong|incorrect|too|short|long|weak|already|visible|shown|focused|selected"
                    r"|unavailable|expired|rejected|vac[ií]o|incorrecta?o?|requerid[ao]|oculta|no|inv[aá]lida|the|an?|and|or|is|was|el|la|[yo]|open|running|closed"
                    r"|active|loading|ready|showing|displayed|found", re.IGNORECASE)  # what a field's state can be said with: no password in it
_STRONG = r"(?:passwords?|passcode|passphrase|contrase[ñn]as?|claves?|cvv|cvc|ssn)"  # words that are hardly ever anything but a secret
DIRECT = re.compile(rf"(\b{_STRONG}\s+)(?=\w*\d)\w+", re.IGNORECASE)  # "use password hunter2"
GIVEN = re.compile(rf"\b{_STRONG}\s+(?!(?:field|box|input|manager|app|page|screen|prompt|dialog|window|entry|tab|button|link|form|hint|reset|vault|settings"
                   r"|requirements|strength|to|in|for|on|and|or|of|from|at|again|please|then|is|es|de|en|para|y|o|del|que|si|no|con)\b)\w{3,}", re.IGNORECASE)  # "enter my password gatoazul"
_THING = r"(?:passwords?|passcode|passphrase|pin|contrase[ñn]as?|claves?)"
BEFORE = re.compile(rf"(?P<said>[^\s,;:!?]+(?: [^\s,;:!?]+){{0,4}}) (?:as|is|es|como) (?:(?:the|my|your|our|la|mi|tu|su|el) )?{_THING}\b", re.IGNORECASE)  # "enter Hunter2 as the password"
_LEAD = frozenset(["enter", "type", "use", "put", "set", "write", "say", "give", "please", "pon", "usa", "usar", "escribe", "teclea", "mete", "ingresa", "introduce", "the", "my", "a", "la", "mi", "el"])  # words before the password itself
_ASKS = frozenset(["it", "this", "that", "what", "which", "who", "where", "here", "there", "same", "esto", "eso", "este", "esta", "ese", "que", "cual", "aqui", "ahi", "lo"])  # "what is my password": nothing was given
_SPOKEN = {w: str(n) for words in ("zero one two three four five six seven eight nine", "cero uno dos tres cuatro cinco seis siete ocho nueve")
           for n, w in enumerate(words.split())}  # a card said digit by digit
_RUN = re.compile(r"\d+(?:[ .,_-]{1,2}\d+)*")
PARAM = re.compile(r"([?&;](?:code|pass|passwd|password|pwd|auth|session|sid|otp|pin)=)[^&\s\"'<>]+", re.IGNORECASE)
ZERO = re.compile("[\u200b-\u200d\u2060\ufeff]")  # a hidden character between digits
_STATUS = ("error", "status", "exit", "return", "response", "http")  # "error code is 503" is no secret
EMAIL = re.compile(r"(?<![\w.+%-])[\w.+%-]+@[\w-]+(?:\.[\w-]+)*|\b[\w.]+\s+(?:at|arroba)\s+[\w.]+\s+(?:dot|punto)\s+\w+", re.IGNORECASE)
LONG = re.compile(r"\b(?=\w*\d)(?=\w*[A-Za-z])\w{24,}")  # a key of a shape redact() has not seen
MIXED = re.compile(r"[A-Za-z]\d|\d[A-Za-z]")  # letters and digits in one word: hunter2 is a password, not a button
QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*(?:”|$)|(?<!\w)'[^']*'(?!\w)")
DICTATE = re.compile(r"\b(?:(?:type|write)\b(?!\s+(?:of|is|are|was|and)\b)|escribe|escribir|teclea|teclear|dicta|dictate)\b|\b(?:saying|says|diciendo|que diga|que dice|dile que|tell (?:him|her|them) that"
                     r"|with the (?:text|message)|con el (?:texto|mensaje))\b"
                     r"|\b(?:text|message|whatsapp|tell|dile a|escr[ií]bele|m[aá]ndale)\s+(?!(?:and|or|to|the|a|an|web|on|in|for|from|with|app|this|that|it|me|my|y|o|el|la|de)\b)\w+[\s,:;-]+\w+"
                     r"|\b(?:change|replace|cambia|reemplaza)\b.+\b(?:to|por)\s+\w+\s+\w+", re.IGNORECASE)  # a message verb, a name, then a body; or a change to new words
_PROSE = ("is", "of", "object", "mismatch", "error", "failed", "did", "was", "not", "name", "field", "checking", "hint")  # `type` that is not a command


def _luhn(digits: str) -> bool:
    return sum(int(c) if i % 2 == 0 else sum(divmod(2 * int(c), 10)) for i, c in enumerate(reversed(digits))) % 10 == 0


def cards(said: str) -> set[str]:
    """Every run of 13 to 19 digits (spaces, dots, dashes or said digit by digit) that passes the card check; a phone or an order number rarely does."""
    found: set[str] = set()
    for run in _RUN.findall(re.sub(r"[^\W\d_]+", lambda m: _SPOKEN.get(m[0].lower(), m[0]), said)):
        groups = re.findall(r"\d+", run)[:40]
        for i in range(len(groups)):
            digits = ""
            for g in groups[i:]:
                digits += g
                if len(digits) > 19:
                    break
                if len(digits) >= 13 and _luhn(digits):
                    found.add(digits)
    return found


def given_first(said: str) -> set[str]:
    """The words said before "as my password" (any order, either language): they are the password, unless they only point at it ("it", "what")."""
    found = set()
    for m in BEFORE.finditer(said):
        words = m["said"].split()
        while words and words[0].lower() in _LEAD:
            words.pop(0)
        if words and words[-1].lower() not in _ASKS:
            found.add(" ".join(words))
    return found


def typed_in(text: str) -> set[str]:
    """What a `type` step types: each quoted string (any case, any quotes), else the bare rest of the line; also with \\" unescaped."""
    found = set()
    for line in TYPED.finditer(text.translate(_SMART)):  # the same length, so spans in it are spans in `text`
        a, rest = line.start(1), line.group(1)
        found.update(text[a + m.start(2) : a + m.end(2)] for m in STRING.finditer(rest))
        if not STRING.search(rest) and (bare := BARE.fullmatch(rest)):
            found.add(text[a + bare.start(1) : a + bare.end(1)])
    return found | {t.replace('\\"', '"') for t in found}


def _command(text: str, at: int) -> bool:
    """Does a `type` at this place begin a line (or a step after a colon or bracket), not stand in a sentence?"""
    i = at - 1
    while i >= 0 and text[i] == " ":
        i -= 1
    return i < 0 or text[i] in "\n(:;"


def typed_line(m: re.Match[str], text: str) -> str:
    """One `type` line: its quoted strings go; a bare one (the line is a command, not a sentence) goes whole."""
    out, quoted = STRING.subn('"…"', m.group().translate(_SMART))
    rest = m.group(1)
    bare = BARE.fullmatch(rest)
    if quoted or not bare or not bare.group(1) or not _command(text, m.start()) or re.match(r"\w*", bare.group(1)).group().lower() in _PROSE:
        return out
    return m.group()[: len(m.group()) - len(rest) + bare.start(1)] + "…"


def scrub(text: str, *typed: str) -> str:
    """Text with what he typed taken out: the quoted text of a `type` step, any typed text seen (4+ characters), numbers in quotes."""
    text = TYPED.sub(lambda m: STRING.sub('"…"', m.group().translate(_SMART)), text)
    for t in typed:
        if len(t) >= 4 and t.lower() in text.lower():  # a long paste is not compiled into a pattern unless it is here
            text = re.sub(re.escape(t), "…", text, flags=re.IGNORECASE)
    return QUOTED.sub(lambda m: NUMBERS.sub("…", m.group()), text)  # a name on the screen can be a number too


def _phrase(m: re.Match[str], text: str) -> str:
    """What follows "password is" goes, unless it only says what state the field is in."""
    words = re.findall(r"[\w'-]+", m["rest"].lower())
    before = text[: m.start()].split()[-1:] or [""]
    if before[0].lower() in _STATUS or (words and len(words) <= 4 and all(_STATE.fullmatch(w) for w in words)):
        return m.group()
    return m.group()[: m.start("rest") - m.start()].rstrip("\"'“‘ ") + " …"


def _short(m: re.Match[str]) -> str:
    """A quoted name stays if it is short and plain, as a button's or a page's name is."""
    inner = m.group()[1:-1]
    return m.group() if len(inner) <= 40 and len(inner.split()) <= 4 and not MIXED.search(inner) else '"…"'


def clean(text: str, *, plain: bool = False, light: bool = False, keys: list[str] | None = None, typed: bool = True, keep: bool = False) -> str:
    """`text` with every secret taken out. plain: quoted names under 5 words stay (a refusal names its button); light: the list's own fields;
    keys: the configured key values (else read from the environment now); typed: False when the caller has already dealt with `type` lines;
    keep: every quoted name stays (the text of a screen)."""
    text = EMAIL.sub("an email address", mask(ZERO.sub("", text), configured_secrets() if keys is None else keys))
    text = PARAM.sub(r"\1…", DIRECT.sub(r"\1…", text))
    text = SECRET.sub(lambda m: _phrase(m, text), text)
    if light:
        return text
    text = TYPED.sub(lambda m: typed_line(m, text), text) if typed else text
    text = numbers(LONG.sub(MARK, text))
    return text if keep else QUOTED.sub(_short if plain else '"…"', text)


def request_kind(said: str) -> str:
    """What a request is, if it must not be kept: he gave a secret, or he dictated text. "" for an ordinary one."""
    return GAVE if SECRET.search(said) or GIVEN.search(said) or given_first(said) or cards(said) else DICTATED if DICTATE.search(said) else ""


def secret_words(said: str) -> set[str]:
    """The words he gave as the secret in a request: what follows "password is", the word after "password". An echo of them, in any later text, goes too."""
    found: set[str] = set()
    for m in SECRET.finditer(said):
        chunk = re.split(r"[,;]| (?:and|then|y|luego)\b", m["rest"])[0].strip(" .!?")
        found |= {chunk, *(w for w in chunk.split() if len(w) >= 5)}
    found |= {m.group().split()[-1] for pattern in (DIRECT, GIVEN) for m in pattern.finditer(said)}
    for chunk in given_first(said):
        found |= {chunk, *(w for w in chunk.split() if len(w) >= 5)}
    found |= cards(said)
    return {w[:60] for w in found if len(w) >= 4}


def shown_title(title: str) -> str:
    """A request's title as the app lists it: one that gives a secret loses it, any other stays as he said it, less keys and card numbers."""
    if request_kind(title) != GAVE:
        return numbers(redact(title))
    text = clean(title, plain=True, typed=False, keep=True)
    for words in sorted(secret_words(title), key=len, reverse=True):
        text = re.sub(re.escape(words), "…", text, flags=re.IGNORECASE)
    return text


def _code(why: str) -> str:
    """The reason's code: what stands before the first colon, else the whole reason if it is short."""
    head = why.partition(": ")[0]
    return head if head != why and len(head) <= 60 else why if len(why) <= 40 else ""


def _walk(value: Any, keys: list[str], **how: bool) -> Any:
    if isinstance(value, str):
        return clean(value, keys=keys, **how)
    if isinstance(value, list):
        return [_walk(v, keys, **how) for v in value]
    if isinstance(value, dict):
        return {k: _walk(v, keys, **(how | {"light": k in LIGHT})) for k, v in value.items()}
    return value


def clean_row(row: dict[str, Any]) -> dict[str, Any]:
    """One row of the list, every string in it cleaned and capped; a request that gave a secret or dictated text keeps its kind and the reason's code."""
    said = str(row.get("asked") or "")
    out = _walk(row, configured_secrets(), plain=row.get("kind") in PLAIN)
    for key, cap in CAPS.items():
        if isinstance(out.get(key), str):
            out[key] = out[key][:cap]
    if mark := said if said in (GAVE, DICTATED) else request_kind(said):
        out["asked"] = mark
        if isinstance(out.get("why"), str) and row.get("kind") not in OWN:
            out["why"] = _code(out["why"])
    return out
