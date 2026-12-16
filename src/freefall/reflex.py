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
from typing import NamedTuple

from . import article, files_said, instant, quick
from .act.keys import parse_combo
from .commands import element_name, parse_line, quote
from .elements import ACTIONABLE, TEXT_ROLES, ElementTable
from .reflex_words import CLOSING, ONE_WAY, ORDINALS, SAME_THING
from .safety.offline import BROWSERS, judge_name, offline_verdict
from .textfold import fold

MIN_SCORE = 0.80
LEAD = 0.10
ROLE_PENALTY = 0.25
KIND_LACK = 0.12  # a kind of thing he said (folder, tab) that the name lacks: another name that has it wins
MAX_TARGET_WORDS = 5
MAX_SEARCH_WORDS = 6
MENU_ROLE = "AXMenuItem"
SEARCH_ROLES = frozenset({"AXSearchField"})
ROLE_WORDS = {
    "button": frozenset({"AXButton", "AXMenuButton", "AXPopUpButton"}),
    "link": frozenset({"AXLink"}),
    "field": TEXT_ROLES,
    "box": TEXT_ROLES,
    "bar": frozenset({"AXTextField", "AXSearchField", "AXComboBox"}),
}
ARTICLES = frozenset({
    "the", "a", "an", "my", "this", "that", "please", "to", "as", "and", "of", "it", "me", "now",
    "el", "la", "los", "las", "un", "una", "en", "al", "del", "este", "esta", "ese", "esa", "esto", "eso",
})
ROLE_NOUNS = frozenset({"button", "link", "field", "box", "bar", "icon", "menu", "option", "item", "row", "checkbox", "toggle", "switch"})
KINDS = {  # the kind of thing a word names: said or named, it never counts as part of the name, but two different kinds never match
    "tab": "tab", "pestana": "tab", "folder": "folder", "carpeta": "folder", "channel": "channel", "canal": "channel", "app": "app",
    "session": "chat", "sessions": "chat", "sesion": "chat", "chat": "chat", "conversation": "chat", "conversacion": "chat",
    "file": "file", "archivo": "file", "article": "article", "articulo": "article", "video": "video",
}
FREE_KINDS = frozenset({"chat", "file", "article", "video"})  # a name that lacks one of these loses nothing
FILLERS = frozenset({"one", "ones", "with", "con", "de"})
STOP_WORDS = ARTICLES | ROLE_NOUNS | FILLERS | KINDS.keys()
FOCUS_SEARCH_WORDS = frozenset({"search", "search field", "the search field"})
PRESS_VERBS = (
    r"(?:click|press|tap|hit|push|select|choose|pick|toggle|activate|add|start"
    r"|haz\s+clic\s+en|haz\s+click\s+en|click\s+en|presiona|pulsa|toca|selecciona)(?:\s+on)?"
)
NAV_VERBS = (
    r"(?:go\s+to|goto|go|switch\s+to|open|show|take\s+me\s+to|navigate\s+to"
    r"|jump\s+to|bring\s+up|ve\s+a|abre|abreme|muestra|ir\s+a)"
)
SEARCH_VERBS = r"(?:search|look\s+up|busca(?:r)?)(?:\s+for)?"
_VERB_OBJECT = re.compile(rf"^(?:{PRESS_VERBS}|{NAV_VERBS})\s+(.+)$")
_SEARCH_VERB = re.compile(rf"^{SEARCH_VERBS}\b")
_SEARCH_QUERY = re.compile(rf"^{SEARCH_VERBS}\s+(?!for$)(.+)$")
_A_LITTLE = re.compile(r"\ba (?:little|tiny|wee)(?: bit)?$|\ba bit$")  # a scroll that "more" may follow
_SEARCH_PRONOUN = re.compile(rf"\b(?:and\s+(?:{PRESS_VERBS}|{NAV_VERBS}|{SEARCH_VERBS})|then|it|them|this|that)\b")
_NEEDS_THOUGHT = re.compile(r"\b(?:and then|then|so that|which|if|because|but)\b|[;:?]")
_CLAUSE_BREAK = re.compile(r"\s*(?:;|,?\s*\b(?:and\s+)?then\b)\s*", re.IGNORECASE)
_CONDITION = re.compile(r"\b(?:if|when|whenever|unless|until|once|after|before|while|don.?t|do not|never)\b", re.IGNORECASE)
_SEARCH_RAW = re.compile(rf"\b{SEARCH_VERBS}\s+(.+?)(?:[\s,]+please)?[\s.!]*$", re.IGNORECASE)
_PLACE = re.compile(r"^(.+?)\s+in\s+(my\s+)?(\w+(?:\s\w+)?)$", re.IGNORECASE)
_SETTINGS_ASK = re.compile(r"(?:open|show|go to|abre|muestra|ve a|ir a)(?: (?:the|my|el|mi))? (?:settings|preferences|preferencias|ajustes|configuracion)")
_PLAIN_QUERY = re.compile(r"\w+(?:[ '\-]\w+)*")  # words only: no address, no scheme
_NO_KINDS: frozenset[str] = frozenset()
_ROLE_KINDS = {"AXTab": frozenset({"tab"})}
_TITLE_END = re.compile(r"\s+[-|–—]\s+")  # a page title ends in its site: "Inbox (3) - Gmail"
_HINT = re.compile(r"\s*(?:\([^()]{1,12}\)|\bkeyboard shortcut \S+)\s*$", re.IGNORECASE)  # "Pause (k)": the key it shows is not its name
_BARE = frozenset({"skip"})  # a player's one button, said alone
_HISTORY = {"undo": "undo", "deshacer": "undo", "deshaz": "undo", "redo": "redo", "rehacer": "redo", "rehaz": "redo"}
_COUNT = re.compile(r"^\(\d+\)\s*")
PAGE_MENUS = frozenset({"history", "historial", "bookmarks", "marcadores", "open recent", "abrir recientes"})  # lists of pages, not commands


@dataclass(frozen=True)
class Reflex:
    lines: tuple[str, ...]  # today's command grammar, e.g. ("press #12",) or ("press cmd+n",)
    kind: str  # "element" | "menu" | "instant" | "read"
    early: bool  # harmless: may run while he is still talking
    why: str = ""  # an instant command that cannot run here, in plain words (then no lines)


class _Phrase(NamedTuple):
    """Words spoken or named: the ones that tell things apart, the kinds of thing, and every skipped kind or filler."""

    words: tuple[str, ...]
    kinds: frozenset[str]
    soft: frozenset[str]


@dataclass(frozen=True)
class _Option:
    kind: str
    role: str
    name: str
    named: _Phrase  # set once
    key: tuple  # two options with the same key are the same thing: the menu item hides behind its button
    enabled: bool
    lines: tuple[str, ...] | None  # None: a reflex cannot press it, but it still competes
    early: bool


def find(text: str, *, table: ElementTable | None = None, menu: Sequence[dict] = (), size: tuple[int, int] | None = None,
         pointer: tuple[int, int] | None = None, last_scroll: tuple | None = None, now: float | None = None,
         app: str | None = None) -> Reflex | None:
    """The one command the request names: an instant one when the frame `size` is given, else a control on this screen."""
    words = instant.without_fillers(_norm(text))
    if tab := _open_tab_or_file(words, table, size):
        return tab
    if size is not None:
        if own := _own_settings(words, table, menu, app) or _already(words, table):
            return own
        if intent := _on_site(words, text, app, table) or instant.match(text, last_scroll=last_scroll, now=now, app=app, menu=menu, listed=quick.names(table)):
            try:
                return Reflex(tuple(instant.plan(intent, *size, pointer)), "instant", not (_more_may_follow(words, text, last_scroll, now) or quick.is_search(intent)))
            except instant.InstantError as exc:
                return Reflex((), "instant", False, str(exc))
    if _NEEDS_THOUGHT.search(text.lower()):
        return None
    if _in_browser(app) and article.asked(words) and (said := article.lines(table)):
        return Reflex(said, "read", False)  # the Mac voice reads the paragraphs on screen
    if words in FOCUS_SEARCH_WORDS:
        return _search_field(table, None)
    if _SEARCH_VERB.match(words):
        raw = _SEARCH_RAW.search(text)
        query = _search_query(words) and raw and _without_place(quick.asked_for(raw.group(1)), app)
        return _search_field(table, query, app, menu) if query else None
    return _press(table, menu, words)


def _on_site(words: str, text: str, app: str | None, table: ElementTable | None) -> instant.Intent | None:
    """His words on a page of a site with its own keys and search: its video keys, or its own results."""
    said = quick.on_site(words, instant.without_fillers(text.strip().rstrip(" .!,?")), app, table)
    return None if said is None else instant.Intent("open", text=said) if isinstance(said, str) else instant.Intent("press", keys=said)


def _more_may_follow(words: str, text: str, last_scroll: tuple | None, now: float | None) -> bool:
    """"Scroll down a little" may be "...a little more": it waits for the final text (a step run early is one too many)."""
    return bool(_A_LITTLE.search(words) and instant.match(f"{text} more", last_scroll=last_scroll, now=now))


_NEW_OR_APP = re.compile(r"(?:open|launch|start|abre|abrir)\b|.*\b(?:new|nueva)\b", re.IGNORECASE)  # "open slack" is the app, "open a new tab" a new one
_NAMED_TAB = re.compile(r"^(?!.*\b(?:new|nueva)\b).*\b(?:tab|pesta[ñn]a)\b", re.IGNORECASE)


def _open_tab_or_file(words: str, table: ElementTable | None, size: tuple[int, int] | None) -> Reflex | None:
    if tab := _open_tab(words, table):
        return tab
    lines = size is not None and files_said.lines(words)
    return Reflex(lines, "instant", False) if lines else None


def _open_tab(words: str, table: ElementTable | None) -> Reflex | None:
    """"go to gmail", "click on the youtube tab": the one open tab with that name or that site is pressed, and no new one opens."""
    if table is None or not (match := _VERB_OBJECT.match(words)):
        return None
    said = _phrase(match.group(1))
    if said.kinds - {"tab"} or len(said.words) > MAX_TARGET_WORDS or _NEW_OR_APP.match(words) and not _NAMED_TAB.search(words):
        return None
    hits = [n for n, el in table.elements.items() if el.get("role") == "AXTab" and el.get("enabled") is not False
            and _tab_called(said.words, element_name(el))]
    return Reflex((f"press #{hits[0]}",), "element", True) if len(hits) == 1 else None


def _tab_called(words: tuple[str, ...], title: str) -> bool:
    """He said the tab's site (the end of its title) in full, or its whole title well enough."""
    site = _COUNT.sub("", _TITLE_END.split(title.strip())[-1])
    return _phrase(site).words == words or _match_score(words, _phrase(title).words) >= MIN_SCORE


def _already(words: str, table: ElementTable | None) -> Reflex | None:
    said = quick.already(words, quick.names(table))
    return Reflex((), "instant", False, said) if said else None


def _own_settings(words: str, table: ElementTable | None, menu: Sequence[dict], app: str | None) -> Reflex | None:
    """"open settings" opens the Settings of the app in front when it has them; "open system settings" is the Mac's. Finder is the desktop: the Mac's."""
    if not _SETTINGS_ASK.fullmatch(words) or _norm(app or "") == "finder":
        return None
    return _press(table, menu, "settings")


def clauses(text: str) -> list[str]:
    """Split a request at "then" and ";": "open Notes then make a note" -> two clauses.

    A request with a condition ("if", "until", "don't"...) stays whole: its command never runs alone.
    """
    if _CONDITION.search(text):
        return [text.strip()] if text.strip() else []
    parts = (part.strip() for part in _CLAUSE_BREAK.split(text))
    said = [part for part in parts if part]
    return [_in_new_tab(part) if i and _ASKS_TAB.fullmatch(_norm(said[i - 1])) else part for i, part in enumerate(said)]


_ASKS_TAB = re.compile(r"(?:open |abre )?(?:a |una )?(?:new tab|nueva pesta[ñn]a|pesta[ñn]a nueva)")


def _in_new_tab(part: str) -> str:
    """"New tab, then go to youtube": a site he names next opens there, never in a tab that shows it already."""
    opens = re.sub(r"^(?:go to|ve a|ir a)\s+", "open ", part, flags=re.IGNORECASE)
    return opens if instant.match(opens) else part


def _norm(text: str) -> str:
    """Lower case, no accents, punctuation gone, "&" as "and", words joined by one space."""
    plain = fold(text).encode("ascii", "ignore").decode().lower()
    plain = plain.replace("&", " and ").replace("'", "").replace("-", "")
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", plain).split())


def _phrase(text: str) -> _Phrase:
    """The words that tell things apart (all of them when there are no others), the kinds of thing and the skipped words."""
    said = _norm(_HINT.sub("", text) or text).split()
    soft = frozenset(w for w in said if w in KINDS or w in FILLERS)
    return _Phrase(tuple(w for w in said if w not in STOP_WORDS) or tuple(said), frozenset(KINDS[w] for w in soft if w in KINDS), soft)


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


def _search_field(table: ElementTable | None, query: str | None, app: str | None = None, menu: Sequence[dict] = ()) -> Reflex | None:
    """Focus the one search field on screen, or type the query into it."""
    field = _only_search_field(table)
    if field is None:
        return None
    n, el = field
    if el.get("enabled") is False:
        return None
    if query is None:
        return Reflex((f"focus #{n}",), "element", early=True)
    line = f"type #{n} {quote(query)}"
    return Reflex((line, *_submit(line, query, table, app, menu)), "element", early=False)


def _in_browser(app: str | None) -> bool:
    return re.sub(r"[^a-z0-9]", "", (app or "").lower()) in BROWSERS


def _submit(line: str, query: str, table: ElementTable | None, app: str | None, menu: Sequence[dict]) -> tuple[str, ...]:
    """Return after a query typed in a browser's bar, so it runs; never for an address, and only when the guard lets Return run without asking.

    Other apps filter as he types, and a Return there would open the top hit.
    """
    if not _in_browser(app) or not _PLAIN_QUERY.fullmatch(query):
        return ()
    typed, enter = parse_line(line, elements=table), parse_line("press return")
    return ("press return",) if offline_verdict(enter, app=app, table=table, after=typed, menu=menu).action == "allow" else ()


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
    target = _phrase(target_words)
    if not target.words or len(target.words) > MAX_TARGET_WORDS or (ORDINALS.intersection(target.words) and {"one", "ones"} & target.soft):
        return None  # "the first one" is a place in a list, not a name
    roles = set().union(*(ROLE_WORDS[w] for w in target_words.split() if w in ROLE_WORDS))
    elements = _element_options(table)
    shown = {option.key for option in elements}
    options = elements + [o for o in map(_menu_option, menu) if o.key not in shown]
    options = [o for o in options if o.role != "AXLink" and _skip_ad(o)] if words in _BARE else options  # "Skip navigation" is not the player's Skip
    spoken = list(dict.fromkeys((target, _phrase(words))))
    owners = _owners(options) if _VERB_OBJECT.match(words) or words in _BARE else {}  # a short name needs a verb: a bare word is not a request
    aliases = frozenset().union(*(_ALIASES.get(" ".join(p.words), ()) for p in spoken))
    best = _pick(options, spoken, aliases, roles, owners) or _history(target, options)  # a page's own Undo (Gmail's undo send) wins
    if best is None or best.lines is None or not best.enabled:
        return None
    return Reflex(best.lines, best.kind, best.early)


def _skip_ad(option: _Option) -> bool:
    return option.named.words[:1] == ("skip",) and set(option.named.words[1:]) <= {"ad", "ads"}


def _history(spoken: _Phrase, options: list[_Option]) -> _Option | None:
    """"undo" is the app's own Undo item whatever it adds ("Undo Typing"): the one menu item that starts with that word."""
    kind = _HISTORY.get(spoken.words[0]) if len(spoken.words) == 1 else None
    hits = [o for o in options if o.kind == "menu" and o.named.words and _HISTORY.get(o.named.words[0]) == kind]
    return hits[0] if kind and len(hits) == 1 else None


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
    name = element_name(el)
    return _Option(
        kind="element",
        role=role,
        name=name,
        named=(named := _phrase(name)),
        key=_key(named),
        enabled=el.get("enabled") is not False,
        lines=(f"{'focus' if focus else 'press'} #{n}",) if role in ACTIONABLE else None,
        early=focus or role == "AXTab",
    )


def _menu_option(item: dict) -> _Option:
    path, keys = item.get("path"), item.get("keys")
    name = str(path[-1]) if isinstance(path, list) and path else ""
    combo = parse_combo(keys) if isinstance(keys, str) else None
    lines = (f"press {'+'.join(combo)}",) if combo and not judge_name(name) else _menu_path_line(path) if not keys else None
    return _Option(
        kind="menu",
        role=MENU_ROLE,
        name=name,
        named=(named := _phrase(name)),
        key=_key(named),
        enabled=item.get("enabled") is True,
        lines=lines,
        early=False,
    )


def _menu_path_line(path: object) -> tuple[str, ...] | None:
    """`menu "File > Export as PDF…"` for an item with no shortcut; the guard still judges every title on the path."""
    if not (isinstance(path, list) and len(path) > 1 and all(isinstance(t, str) and t.isprintable() and ">" not in t for t in path)):
        return None
    if _norm(path[0]) in PAGE_MENUS or any(judge_name(t) for t in path):
        return None
    return (f"menu {quote(' > '.join(path))}",)


def _pick(options: list[_Option], phrases: list[_Phrase], aliases: frozenset[tuple[str, ...]], roles: set[str],
          owners: dict[str, set]) -> _Option | None:
    """The one clear best option, or None when the best is weak or tied."""
    scored = []
    for option in options:
        score, phrase = _best_for(option, phrases, aliases, roles, owners)
        if score > 0:
            scored.append((score, option, phrase))
    scored.sort(key=lambda found: found[0], reverse=True)
    if not scored or scored[0][0] < MIN_SCORE:
        return None
    if len(scored) > 1 and scored[0][0] - scored[1][0] < LEAD:
        return None
    _, best, phrase = scored[0]
    short = phrase is not _EXACT and _match_score(phrase.words, best.named.words) < MIN_SCORE
    return None if _loose_and_risky(best, phrase, short) else best


def _best_for(option: _Option, phrases: list[_Phrase], aliases: frozenset[tuple[str, ...]], roles: set[str],
              owners: dict[str, set]) -> tuple[float, _Phrase]:
    """The best score any spoken phrase gives this option, and the phrase; another name for it counts as said exactly."""
    score, phrase = max(((_score(option, p, roles, owners), p) for p in phrases), key=lambda pair: pair[0])
    if option.named.words in aliases and not option.named.kinds and (exact := 1 - _role_penalty(option, roles)) > score:
        return exact, _EXACT
    return score, phrase


def _role_penalty(option: _Option, roles: set[str]) -> float:
    return ROLE_PENALTY if roles and option.role not in roles else 0.0


def _score(option: _Option, spoken: _Phrase, roles: set[str], owners: dict[str, set]) -> float:
    named = option.named
    if spoken.kinds and named.kinds and spoken.kinds.isdisjoint(named.kinds):
        return 0.0  # "new folder" is never "New Tab"
    base = _match_score(spoken.words, named.words)
    if 0 < base < MIN_SCORE and _alone(spoken.words, option.key, owners):
        base = MIN_SCORE  # "carlos" is "Carlos Ruiz" when no other listed name has the word
    if base:
        base -= _role_penalty(option, roles)
    if base and spoken.kinds - named.kinds - FREE_KINDS - _ROLE_KINDS.get(option.role, _NO_KINDS):
        base -= KIND_LACK
    return base


def _loose_and_risky(option: _Option, spoken: _Phrase, short: bool = False) -> bool:
    """A name that sends, deletes or closes never gets pressed because a word he said was skipped: "send the file" is not "Send".
    A short name ("send" for "Send Later") is as loose: whatever the guard would ask about must be said in full."""
    if not (short or spoken.soft - option.named.soft):
        return False
    verdict = judge_name(option.name)  # skipped words: one that waits for his Yes is safe, only a countdown goes ahead alone
    return bool(verdict if short else verdict and verdict.auto) or not CLOSING.isdisjoint(option.named.words)


def _stem(word: str) -> str:
    return word.removesuffix("s")


def _owners(options: list[_Option]) -> dict[str, set]:
    """Which things carry each word in their names."""
    owners: dict[str, set] = {}
    for option in options:
        for word in option.named.words:
            owners.setdefault(_stem(word), set()).add(option.key)
    return owners


def _alone(words: Sequence[str], key: tuple, owners: dict[str, set]) -> bool:
    """Every word he said is in this one name and in no other listed name."""
    return bool(owners) and all(owners.get(_stem(word)) == {key} for word in words)


def _key(named: _Phrase) -> tuple:
    return (_GROUP.get(" ".join(named.words), named.words), named.kinds)


def _alias_tables() -> tuple[dict[str, frozenset[tuple[str, ...]]], dict[str, int]]:
    """What else the same words are called ("refresh" is "Reload"), and which group each name belongs to."""
    groups = [[_phrase(text).words for text in group] for group in SAME_THING]
    aliases = {" ".join(w): frozenset(o for o in group if o != w) for group in groups for w in group}
    aliases |= {key: frozenset(_phrase(t).words for t in names) for key, names in ONE_WAY.items()}
    return aliases, {" ".join(w): i for i, group in enumerate(groups) for w in group}


_ALIASES, _GROUP = _alias_tables()
_EXACT = _Phrase((), _NO_KINDS, _NO_KINDS)  # said with no word skipped


def _match_score(words: Sequence[str], name_words: Sequence[str]) -> float:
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


def _each_word_found(words: Sequence[str], name_words: Sequence[str]) -> bool:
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
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] - diff[0] == 1 and a[diff[0] : diff[1] + 1][::-1] == b[diff[0] : diff[1] + 1])
    short, long = sorted((a, b), key=len)
    if len(long) - len(short) != 1 or long.startswith(short) or long.endswith(short):
        return False
    return any(long[:i] + long[i + 1 :] == short for i in range(1, len(long) - 1))
