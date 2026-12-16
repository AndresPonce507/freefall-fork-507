""""Read me this article": the Mac voice reads the paragraphs on screen, one `say` each, and no model is asked (and none sees the page)."""
from __future__ import annotations

import re

from .commands import element_name, quote
from .elements import ElementTable

MIN_WORDS = 6  # shorter texts are menus, buttons and captions, not the article
ALOUD_CHARS = 1500  # about 4 minutes: while the voice speaks the mic is deaf, so a stop word cannot end a longer read yet
CUT_AT = 400  # a paragraph the wire cut here ends mid-sentence: it is read to its last full sentence
_NOUN = r"(?:article|page|story|post|articulo|pagina|nota|noticia)"
_ALOUD = r"(?:out loud|aloud|out|en voz alta)"
_PHRASE = re.compile(
    rf"(?=.*\b{_NOUN}\b)(?:read|leeme|lee|leelo|leela)(?: me)?"
    rf"(?: (?:this|that|the|it|esta|este|esto|la|el|lo))?(?: {_NOUN})?(?: to me)?(?: {_ALOUD})?"
)


def asked(words: str) -> bool:
    """`words` (normal form, no fillers) are all of a request to read the page aloud, naming it; "read it to me", "read the next page" and "read this email" are not."""
    return _PHRASE.fullmatch(words) is not None


def _sentences(text: str) -> str:
    if len(text) < CUT_AT:
        return text
    end = max(text.rfind(c) for c in ".!?")
    return text[: end + 1] if end > 0 else text


def lines(table: ElementTable | None) -> tuple[str, ...]:
    """One `say` line per paragraph of the table, in its reading order, up to ALOUD_CHARS; () when no paragraph is on screen."""
    out, room = [], ALOUD_CHARS
    for el in table.elements.values() if table else ():
        if el.get("role") != "AXStaticText" or el.get("read") is True:
            continue
        text = _sentences(el.get("value") or element_name(el))
        if len(text.split()) >= MIN_WORDS and len(text) <= room:
            out.append(f"say {quote(text)}")
            room -= len(text)
    return tuple(out)
