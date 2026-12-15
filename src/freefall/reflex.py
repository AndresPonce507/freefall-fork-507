"""Reflex: answer a spoken request with no model. The one matcher.

The brain tries this on each spoken request before it asks a model. It tries
the instant grammar first (instant.py), then matches the words against the
buttons, fields and rows of the front app, and against the menu items that
have a shortcut. It acts only on a clear best match. A
tie, a weak match, a word nothing accounts for, or a request that needs
thinking gives None, and the request goes on to the model.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from . import instant
from .act.keys import parse_combo
from .commands import element_name, quote
from .elements import ACTIONABLE, TEXT_ROLES, ElementTable
from .safety.offline import judge_name
from .textfold import fold

MIN_SCORE = 0.80
LEAD = 0.10
ROLE_PENALTY = 0.25
MAX_TARGET_WORDS = 5
MAX_SEARCH_WORDS = 6
MENU_ROLE = "AXMenuItem"
SEARCH_ROLES = frozenset({"AXSearchField"})
ROLE_WORDS = {
    "button": frozenset({"AXButton", "AXMenuButton", "AXPopUpButton"}),
    "link": frozenset({"AXLink"}),
    "tab": frozenset({"AXTab"}),
    "field": TEXT_ROLES,
    "box": TEXT_ROLES,
    "bar": frozenset({"AXTextField", "AXSearchField", "AXComboBox"}),
}
STOP_WORDS = frozenset({
    "the", "a", "an", "my", "this", "that", "please", "to", "as", "and", "of", "it", "me", "now",
    "el", "la", "los", "las", "un", "una", "en", "al", "del", "de",
    "tab", "button", "link", "field", "box", "bar", "icon", "menu", "option", "item", "row",
    "checkbox", "toggle", "switch", "channel", "folder", "app",
})
FOCUS_SEARCH_WORDS = frozenset({"search", "search field", "the search field"})
PRESS_VERBS = (
    r"(?:click|press|tap|hit|push|select|choose|pick|toggle|activate|add"
    r"|haz\s+clic\s+en|haz\s+click\s+en|click\s+en|presiona|pulsa|toca|selecciona)(?:\s+on)?"
)
NAV_VERBS = (
    r"(?:go\s+to|goto|go|switch\s+to|open|show|take\s+me\s+to|navigate\s+to"
    r"|jump\s+to|bring\s+up|ve\s+a|abre|muestra|ir\s+a)"
)
SEARCH_VERBS = r"(?:search|look\s+up|busca(?:r)?)(?:\s+for)?"
_VERB_OBJECT = re.compile(rf"^(?:{PRESS_VERBS}|{NAV_VERBS})\s+(.+)$")
_SEARCH_VERB = re.compile(rf"^{SEARCH_VERBS}\b")
_SEARCH_QUERY = re.compile(rf"^{SEARCH_VERBS}\s+(?!for$)(.+)$")
_SEARCH_PRONOUN = re.compile(rf"\b(?:and\s+(?:{PRESS_VERBS}|{NAV_VERBS}|{SEARCH_VERBS})|then|it|them|this|that)\b")
_NEEDS_THOUGHT = re.compile(r"\b(?:and then|then|so that|which|if|because|but)\b|[;:?]")
_CLAUSE_BREAK = re.compile(r"\s*(?:;|,?\s*\b(?:and\s+)?then\b)\s*", re.IGNORECASE)
_CONDITION = re.compile(r"\b(?:if|when|whenever|unless|until|once|after|before|while|don.?t|do not|never)\b", re.IGNORECASE)
_SEARCH_RAW = re.compile(rf"\b{SEARCH_VERBS}\s+(.+?)(?:[\s,]+please)?[\s.!]*$", re.IGNORECASE)
_PLACE = re.compile(r"^(.+?)\s+in\s+(my\s+)?(\w+(?:\s\w+)?)$", re.IGNORECASE)


@dataclass(frozen=True)
class Reflex:
    lines: tuple[str, ...]  # today's command grammar, e.g. ("press #12",) or ("press cmd+n",)
    kind: str  # "element" | "menu" | "instant"
    early: bool  # harmless: may run while he is still talking
    why: str = ""  # an instant command that cannot run here, in plain words (then no lines)


@dataclass(frozen=True)
class _Option:
    kind: str
    role: str
    words: tuple[str, ...]  # the name's content words, set once
    enabled: bool
    lines: tuple[str, ...] | None  # None: a reflex cannot press it, but it still competes
    early: bool


def find(text: str, *, table: ElementTable | None = None, menu: Sequence[dict] = (), size: tuple[int, int] | None = None,
         pointer: tuple[int, int] | None = None, last_scroll: tuple | None = None, now: float | None = None,
         app: str | None = None) -> Reflex | None:
    """The one command the request names: an instant one when the frame `size` is given, else a control on this screen."""
    if size is not None and (intent := instant.match(text, last_scroll=last_scroll, now=now)):
        try:
            return Reflex(tuple(instant.plan(intent, *size, pointer)), "instant", True)
        except instant.InstantError as exc:
            return Reflex((), "instant", False, str(exc))
    if _NEEDS_THOUGHT.search(text.lower()):
        return None
    words = instant.without_fillers(_norm(text))
    if words in FOCUS_SEARCH_WORDS:
        return _search_field(table, None)
    if _SEARCH_VERB.match(words):
        raw = _SEARCH_RAW.search(text)
        query = _search_query(words) and raw and _without_place(raw.group(1), app)
        return _search_field(table, query) if query else None
    return _press(table, menu, words)


def clauses(text: str) -> list[str]:
    """Split a request at "then" and ";": "open Notes then make a note" -> two clauses.

    A request with a condition ("if", "until", "don't"...) stays whole: its command never runs alone.
    """
    if _CONDITION.search(text):
        return [text.strip()] if text.strip() else []
    parts = (part.strip() for part in _CLAUSE_BREAK.split(text))
    return [part for part in parts if part]


def _norm(text: str) -> str:
    """Lower case, no accents, punctuation gone, "&" as "and", words joined by one space."""
    plain = fold(text).encode("ascii", "ignore").decode().lower()
    plain = plain.replace("&", " and ").replace("'", "").replace("-", "")
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", plain).split())


def _content(words: str) -> list[str]:
    return [w for w in words.split() if w not in STOP_WORDS]


def _name_words(name: str) -> tuple[str, ...]:
    return tuple(_content(_norm(name)) or _norm(name).split())


def _without_place(query: str, app: str | None) -> str:
    """"dune in my notes" -> "dune": the app he names is where the field is, not part of the search; "in Mail" only in Mail."""
    place = _PLACE.match(query)
    return place[1] if place and (place[2] or _norm(place[3]) == _norm(app or "")) else query


def _search_query(words: str) -> str | None:
    match = _SEARCH_QUERY.match(words)
    if match is None:
        return None
    query = match.group(1)
    if len(query.split()) > MAX_SEARCH_WORDS or _SEARCH_PRONOUN.search(query):
        return None
    return query


def _search_field(table: ElementTable | None, query: str | None) -> Reflex | None:
    """Focus the one search field on screen, or type the query into it."""
    field = _only_search_field(table)
    if field is None:
        return None
    n, el = field
    if el.get("enabled") is False:
        return None
    if query is None:
        return Reflex((f"focus #{n}",), "element", early=True)
    return Reflex((f"type #{n} {quote(query)}",), "element", early=False)


def _only_search_field(table: ElementTable | None) -> tuple[int, dict] | None:
    if table is None:
        return None
    fields = [(n, el) for n, el in table.elements.items() if _is_search_field(el)]
    return fields[0] if len(fields) == 1 else None


def _is_search_field(el: dict) -> bool:
    role = el.get("role")
    if role in SEARCH_ROLES:
        return True
    return role in TEXT_ROLES and "search" in _norm(element_name(el)).split()


def _press(table: ElementTable | None, menu: Sequence[dict], words: str) -> Reflex | None:
    if not all(isinstance(item, dict) for item in menu):
        return None
    target_words = _verb_object(words)
    target = _content(target_words) or target_words.split()
    if not target or len(target) > MAX_TARGET_WORDS:
        return None
    hints = frozenset(w for w in target_words.split() if w in ROLE_WORDS)
    elements = _element_options(table)
    shown = {option.words for option in elements}
    options = elements + [o for o in map(_menu_option, menu) if o.words not in shown]
    best = _pick(options, (target, _content(words)), hints)
    if best is None or best.lines is None or not best.enabled:
        return None
    return Reflex(best.lines, best.kind, best.early)


def _verb_object(words: str) -> str:
    match = _VERB_OBJECT.match(words)
    return match.group(1) if match else words


def _element_options(table: ElementTable | None) -> list[_Option]:
    if table is None:
        return []
    return [_element_option(n, el) for n, el in table.elements.items()]


def _element_option(n: int, el: dict) -> _Option:
    role = str(el.get("role") or "")
    focus = role in TEXT_ROLES
    return _Option(
        kind="element",
        role=role,
        words=_name_words(element_name(el)),
        enabled=el.get("enabled") is not False,
        lines=(f"{'focus' if focus else 'press'} #{n}",) if role in ACTIONABLE else None,
        early=focus or role == "AXTab",
    )


def _menu_option(item: dict) -> _Option:
    path, keys = item.get("path"), item.get("keys")
    name = str(path[-1]) if isinstance(path, list) and path else ""
    combo = parse_combo(keys) if isinstance(keys, str) else None
    lines = (f"press {'+'.join(combo)}",) if combo and not judge_name(name) else None
    return _Option(
        kind="menu",
        role=MENU_ROLE,
        words=_name_words(name),
        enabled=item.get("enabled") is True,
        lines=lines,
        early=False,
    )


def _pick(options: list[_Option], phrases: tuple[list[str], list[str]], hints: frozenset[str]) -> _Option | None:
    """The one clear best option, or None when the best is weak or tied."""
    scored = []
    for option in options:
        score = max(_score(option, words, hints) for words in phrases)
        if score > 0:
            scored.append((score, option))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    if not scored:
        return None
    best_score, best = scored[0]
    if best_score < MIN_SCORE:
        return None
    if len(scored) > 1 and best_score - scored[1][0] < LEAD:
        return None
    return best


def _score(option: _Option, words: list[str], hints: frozenset[str]) -> float:
    base = _match_score(words, option.words)
    if base and hints and option.role not in _hinted_roles(hints):
        base -= ROLE_PENALTY
    return base


def _hinted_roles(hints: frozenset[str]) -> set[str]:
    return set().union(*(ROLE_WORDS[h] for h in hints))


def _match_score(words: list[str], name_words: Sequence[str]) -> float:
    """1.0 exact, 0.9 one slipped letter, 0.55 to 1.0 when every spoken word is in the name, else 0."""
    if not words or not name_words:
        return 0.0
    said, named = "".join(words), "".join(name_words)
    if said == named:
        return 1.0
    if len(said) >= 6 and _one_slip(said, named):
        return 0.9
    if not _each_word_found(words, name_words):
        return 0.0
    return 0.55 + 0.45 * (len(words) / len(name_words))


def _each_word_found(words: list[str], name_words: list[str]) -> bool:
    unused = list(name_words)
    for word in words:
        match = next((u for u in unused if _same_word(word, u)), None)
        if match is None:
            return False
        unused.remove(match)
    return True


def _same_word(a: str, b: str) -> bool:
    return a == b or a + "s" == b or b + "s" == a


def _one_slip(a: str, b: str) -> bool:
    """One letter changed, swapped with its neighbour, dropped or added inside: "deleted" is not "delete"."""
    if len(a) == len(b):
        diff = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] - diff[0] == 1 and a[diff[0] : diff[1] + 1][::-1] == b[diff[0] : diff[1] + 1])
    short, long = sorted((a, b), key=len)
    if len(long) - len(short) != 1 or long.startswith(short) or long.endswith(short):
        return False
    return any(long[:i] + long[i + 1 :] == short for i in range(1, len(long) - 1))
