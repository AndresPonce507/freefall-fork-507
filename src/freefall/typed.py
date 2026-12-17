"""Text he asks to be typed ("type hello", "write see you Friday no wait Saturday"): his words as said, or None when it reads like a task."""
from __future__ import annotations

import re

from .commands import MAX_TYPE_CHARS
from .textfold import fold

ARTICLE = re.compile(r"^(a|an|the|my|some|this|that|new)\b", re.IGNORECASE)
_MARKS = {"comma": ",", "period": ".", "question mark": "?", "exclamation mark": "!", "exclamation point": "!"}
_SPOKEN_MARK = re.compile(rf"\s*\b({'|'.join(_MARKS)})\b", re.IGNORECASE)
_LINE_BREAK = re.compile(r"\bnew\s*(?:line|paragraph)\b", re.IGNORECASE)
_NOISE = re.compile(r"\b(?:um+|uh+|er+|erm|hmm+|eh|type|press|click|enter|return)\b|\beste\s*$", re.IGNORECASE)  # words that are not text; "este" only as the last one
HESITATION = re.compile(r"^(?:(?:um+|uh+|er+|erm|hmm+|eh)[,\s]+)+", re.IGNORECASE)  # "um" right after the verb: not his words
_NOT_TEXT = re.compile(r"(?:me|us|him|her|them|it|something|anything|up|down|out|back|code|tests?|docs?|documentation|you|your|his|their|our|here|there|soon|again)\b", re.IGNORECASE)  # "write me a poem": a task, not text
_TYPED_TASKY = re.compile(r"\b(?:and|then|so\s+that|which|if)\b|[;:]|\b(?:in|into|on|onto|inside)\s+(?:the|this|my)\s+(?:box|field|chat|bar|search)\b", re.IGNORECASE)  # typed text: a clause, a step after it, or a place
# "write hello to Ana", "write to mom that ...", "write Ana a message": for a person, so it is no text to type here
_TO_SOMEBODY = re.compile(r"^(?i:to|a|para)\s|\b(?i:to|for|a|para)\s+(?:(?i:my|mi)\s+)?(?:[^\W\d_a-z]\w+(?:\s+[^\W\d_a-z]\w+)?|(?i:mom|mum|dad|mam[aá]|pap[aá]|boss|jef[ea]|wife|husband|espos[oa]))\s*[.!]?$"
                           r"|\b(?i:an?|un|una)\s+(?:\w+\s+)?(?i:message|e-?mail|reply|note|text|mensaje|correo|respuesta|nota)\b")
_CANCEL = re.compile(r"(?:\b(?:scratch|strike)\s+that|\bborra\s+eso|(?:^|,)\s*(?:never\s+mind|forget\s+it|olv[ií]dalo))\W*$", re.IGNORECASE)  # "hello scratch that": he takes it back
_MARK = re.compile(r"[,\s]*\b(?:no,?\s+wait|no,?\s+i\s+meant?|correction|scratch\s+that|no,?\s+digo|quise\s+decir|no,?\s+perd[oó]n)\b[,\s]*", re.IGNORECASE)  # a fix he says mid-dictation
_WEAK = re.compile(r"\b(?:sorry|actually|oops|perd[oó]n|o\s+sea|wait)\b|\S\s+no\b", re.IGNORECASE)  # words that may mean a fix: only Claude can tell
_KINDS = {  # words a one-word fix may swap: a weekday, a month, a number, a time (accents folded)
    "day": re.compile(r"(?:mon|tues|wednes|thurs|fri|satur|sun)day|lunes|martes|miercoles|jueves|viernes|sabado|domingo"),
    "month": re.compile(r"january|february|march|april|june|july|august|september|october|november|december|enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre"),
    "number": re.compile(r"\d+"),
    "time": re.compile(r"\d{1,2}(?::\d\d)?(?:am|pm)|\d{1,2}:\d\d"),
}


def _quoted(s: str) -> str | None:
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'“":
        return s[1:-1]
    if len(s) >= 2 and s[0] == "“" and s[-1] == "”":
        return s[1:-1]
    return None


def repair(body: str) -> str | None:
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


def text(rest: str) -> str | None:
    """What to type for `rest` (the words after "type"): "" when he took it back, None when it is not text to type."""
    q = _quoted(rest)
    if q is not None:
        body = q
    else:
        # Unquoted: literal text only when it does not read like a task
        # ("type a reply to Anna" goes to the model; quote it to type it).
        body = HESITATION.sub("", rest)
        if _CANCEL.search(body):
            return ""
        body = repair(body)
        if body is None or not body or ARTICLE.match(body) or _NOT_TEXT.match(body) or _TYPED_TASKY.search(body) or _TO_SOMEBODY.search(body) or _LINE_BREAK.search(body) or _NOISE.search(body):
            return None
        body = _SPOKEN_MARK.sub(lambda m: _MARKS[m[1].lower()], body)
    if not body or len(body) > MAX_TYPE_CHARS or "\n" in body or not body.isprintable():
        return None
    return body


