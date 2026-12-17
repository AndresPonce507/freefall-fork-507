"""Quick rows: everyday commands the Mac runs alone, English and Spanish, and a search said out loud (round 10).

A row is a whole phrase, never words inside a longer sentence. Its keys run only in an app where they mean that
("close tab" is cmd+w in a browser, but closes a Finder window); there the app's own menu item, when it has one, gives the keys.
Volume, mute, play, pause, a screenshot and the desktop are the system's, not an app's: the Mac sends those keys to the system
(Executor+System.swift). `muteon` / `muteoff` are not keys: the Mac reads whether it is muted and presses mute only when that changes it.
"""
from __future__ import annotations

import functools
import re
from collections.abc import Sequence
from dataclasses import dataclass
from urllib.parse import quote, unquote_plus

from .act.keys import parse_combo
from .commands import element_name
from .elements import ACTIONABLE, EDITABLE
from .textfold import fold

WEB = frozenset(["safari", "chrome", "firefox", "arc", "edge", "brave", "opera", "vivaldi", "chromium", "orion"])  # words of a browser's name
GO = WEB | {"finder"}
TABS = GO | {"terminal", "iterm", "iterm2", "ghostty", "warp"}
ANY = None


@dataclass(frozen=True)
class Row:
    phrase: re.Pattern
    keys: tuple[str, ...]
    menu: tuple[str, ...]  # the app's own menu item for it, by name
    where: frozenset | None
    gives_way: frozenset = frozenset()  # he said one of these words and a listed control has one: the page's own button wins
    unless: frozenset = frozenset()  # the front app's name holds one of these words: the keys mean something else there


def _row(phrase: str, keys: str, menu: tuple[str, ...], where, gives_way: frozenset = frozenset(), unless: frozenset = frozenset()) -> Row:
    """`keys` "" is a row with no keys of its own: it answers only through the app's menu item."""
    return Row(re.compile(phrase), tuple(keys.split("+")) if keys else (), menu, where, gives_way, unless)


_THE = r"(?:(?:the|this|that|my|current|la|esta|esa|actual) )?"
_SOUND = r"(?:the )?(?:volume|sound|music|el volumen|el sonido|la musica)"
PLAYING = frozenset(["play", "pause", "resume", "pausa", "reproducir", "reproduce"])
PLAY_WORDS = frozenset(["play", "resume", "reanuda", "reproduce", "reproducir"])
MUTES = frozenset(["mute", "unmute", "silencia", "silenciar", "desilencia", "mic", "microphone", "microfono"])
CALLS = frozenset(["zoom", "teams", "facetime", "webex", "skype", "discord"])  # words of an app's name: there "mute" is his microphone
_MEDIA = r"(?:the |el |la )?(?:music|song|video|podcast|audio|musica|cancion)"
MEDIA = (
    _row(rf"volume up|turn (?:the )?volume up|turn up {_SOUND}|(?:make it |a bit )?louder|turn it up|(?:raise|increase) {_SOUND}"
         r"|sube (?:el )?volumen|sube la musica|subele(?: el volumen)?|mas alto|mas fuerte|volumen arriba", "volumeup", (), ANY),
    _row(rf"volume down|turn (?:the )?volume down|turn down {_SOUND}|(?:make it |a bit )?(?:quieter|softer)|turn it down|(?:lower|decrease|reduce) {_SOUND}"
         r"|baja (?:el )?volumen|baja la musica|bajale(?: el volumen)?|mas bajo|mas suave|volumen abajo", "volumedown", (), ANY),
    _row(rf"mute(?: it| {_SOUND})?|silencia(?:r)?(?: {_SOUND})?", "muteon", (), ANY, MUTES),
    _row(rf"unmute(?: it| {_SOUND})?|un-mute|quita(?:le)? el silencio|desilencia|activa el sonido", "muteoff", (), ANY, MUTES),
    _row(rf"(?:play|pause|resume|pausa|pausar|reanuda|reproduce|reproducir)(?: it| {_MEDIA})?|dale (?:play|pausa)|(?:stop|para|deten|detiene) {_MEDIA}",
         "playpause", (), ANY, PLAYING),
    _row(r"(?:next|skip)(?: (?:the |this )?(?:song|track))|skip|siguiente (?:cancion|tema)|(?:cancion|tema) siguiente|salta la cancion",
         "nexttrack", (), ANY, frozenset(["skip"])),
    _row(r"(?:previous|last) (?:song|track)|(?:cancion|tema) anterior|anterior (?:cancion|tema)|(?:cancion|tema) previa", "previoustrack", (), ANY),
    _row(r"(?:take (?:a )?|capture (?:the )?)(?:screenshot|screen shot|screen capture|screen)|screenshot|(?:toma|tomar|saca|haz)(?:r)? (?:una )?(?:captura(?: de pantalla)?|pantallazo)"
         r"|captura de pantalla", "cmd+shift+3", (), ANY),
    _row(r"show (?:me )?(?:the |my )?desktop|muestra(?:me)? (?:el )?escritorio|ve al escritorio", "f11", (), ANY),
)
ROWS = (
    _row(r"(?:(?:open|abre|abrir) )?(?:(?:a|an|one|una) )?(?:new tab|nueva pestana|pestana nueva)", "cmd+t", ("new tab",), TABS),
    _row(rf"(?:close|cierra|cerrar) {_THE}(?:tab|pestana)(?: actual)?", "cmd+w", ("close tab",), WEB),
    _row(rf"(?:(?:reopen|re-open|restore|reabre|reabrir|restaura|restaurar) {_THE}(?:last |recently )?(?:closed )?(?:tab|pestana)(?: cerrada)?"
         rf"|(?:open|abre|abrir) {_THE}(?:last |ultima )?(?:closed tab|pestana cerrada))", "cmd+shift+t",
         ("reopen closed tab", "reopen last closed tab"), WEB),
    _row(r"(?:(?:go|navigate|ve|vete|vuelve) (?:back|atras)|atras|regresa|regresar)(?: (?:a|one) page)?|(?:go|ve a|vuelve a) (?:the )?(?:previous page|pagina anterior)",
         "cmd+[", ("back",), GO),
    _row(r"(?:go|navigate) forward(?: (?:a|one) page)?|(?:ve|vete) adelante|avanza|avanzar|(?:go|ve a) (?:the )?(?:next page|pagina siguiente)",
         "cmd+]", ("forward",), GO),
    _row(r"(?:reload|refresh|recarga|recargar|refresca|refrescar|actualiza|actualizar)(?: (?:the|this|that|it|la|esta|esto))?(?: (?:page|tab|pagina))?", "cmd+r",
         ("reload this page", "reload page", "reload"), WEB),
    _row(rf"(?:find|search|busca|buscar)(?: (?:on|in|en))? {_THE}(?:page|pagina)", "cmd+f", ("find", "find on page"), WEB),
    _row(r"(?:(?:go|scroll|jump) (?:(?:back|up) )?to (?:the )?top(?: of (?:the |this )?page)?|(?:the )?top of (?:the |this )?page"
         r"|(?:ve|vete|sube)(?: hasta| a| al)? (?:el |la )?(?:inicio|principio|arriba|parte de arriba)(?: de la pagina)?(?: del todo)?)", "cmd+up", (), WEB),
    _row(r"(?:(?:go|scroll|jump) (?:down )?to (?:the )?bottom(?: of (?:the |this )?page)?|(?:the )?bottom of (?:the |this )?page"
         r"|(?:ve|vete|baja)(?: hasta| a| al)? (?:el |la )?(?:final|fin|abajo|parte de abajo)(?: de la pagina)?(?: del todo)?)", "cmd+down", (), WEB),
    _row(r"(?:(?:go|make it|put it|enter|exit|leave|toggle|ponlo en|pon|sal de|salir de) )?(?:full ?screen|pantalla completa)(?: mode)?",
         "control+cmd+f", ("enter full screen", "exit full screen"), ANY),
    _row(rf"bookmark {_THE}(?:page|tab)|add (?:a )?bookmark|(?:bookmark|marca|agrega|guarda) {_THE}(?:pagina|pestana)(?: (?:en|a) (?:marcadores|favoritos))?", "cmd+d",
         ("bookmark this tab", "bookmark this page", "add bookmark"), WEB),
    _row(r"page down|pagina abajo", "pagedown", (), ANY),
    _row(r"page up|pagina arriba", "pageup", (), ANY),
    *MEDIA,
)
NTH = {w: str(i % 8 + 1) for i, w in enumerate(
    ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "primera", "segunda", "tercera", "cuarta", "quinta", "sexta", "septima", "octava"))}
_NTH_TAB = re.compile(rf"(?:(?:open|go to|switch to|abre|ve a) )?{_THE}(?:({'|'.join(NTH)}) (?:tab|pestana)|(?:tab|pestana) ([1-9]))")


def words_of(app: str | None) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", fold(app or "").lower()))


def _menu_keys(menu: Sequence[dict], names: tuple[str, ...]) -> tuple[str, ...] | None:
    """The keys of the app's enabled menu item with one of `names`; () when it is there but greyed out; None when there is none."""
    for item in menu:
        path = item.get("path") or [""]
        title = " ".join(str(path[-1]).lower().split()).removesuffix("…").removesuffix("...")
        if title in names:
            keys = parse_combo(item["keys"]) if item.get("keys") else None
            return tuple(keys) if keys and item.get("enabled") is not False else ()
    return None


def names(table) -> frozenset[str]:
    """The words in the names of the controls listed on this screen (a page's own Play button)."""
    return frozenset(w for el in (table.elements.values() if table else ()) if el.get("role") in ACTIONABLE for w in words_of(element_name(el)))


@functools.cache
def _rows() -> tuple[Row, ...]:
    from . import rows  # the row modules import this one

    return ROWS + rows.ALL


def _found(low: str) -> Row | None:
    return next((r for r in _rows() if r.phrase.fullmatch(low)), None)


def _gives_way(found: Row, low: str, app: str | None, listed: frozenset) -> bool:
    """A word he said names a control listed on this screen (the page's own button wins), or he mutes in a call (that is his microphone)."""
    if found.keys[:1] in (("muteon",), ("muteoff",)) and words_of(app) & CALLS:
        return True
    return bool(found.gives_way & words_of(low) and found.gives_way & listed)


def already(low: str, listed: frozenset) -> str | None:
    """"play" said while the screen lists a Pause and no Play: it plays already, and the media key would pause it."""
    found = _found(low)
    if found and found.keys == ("playpause",) and words_of(low) & PLAY_WORDS and listed & {"pause", "pausa"} and "play" not in listed:
        return "Already playing."
    return None


def row(low: str, app: str | None, menu: Sequence[dict] = (), listed: frozenset = frozenset()) -> tuple[str, ...] | None:
    """The keys a whole quick phrase presses in `app`, or None: not a quick phrase, or one the keys do not mean there."""
    if (nth := _NTH_TAB.fullmatch(low)) and words_of(app) & WEB:  # cmd+2 is the second tab in a browser
        return ("cmd", NTH.get(nth[1] or "", nth[2]))
    found = _found(low)
    if found is None or _gives_way(found, low, app, listed):
        return None
    here = words_of(app)
    if (found.where is not None and not here & found.where) or found.unless & here:
        return None
    own = _menu_keys(menu, found.menu)
    return (found.keys or None) if own is None else own or None


# ------------------------------------------------------------------ Spanish: the verb a request begins with, in English
_SPANISH = tuple((re.compile(p, re.IGNORECASE), r) for p, r in (
    (r"^escribe\s+", "type "),
    (r"^(?:presiona|pulsa|oprime|aprieta)\s+(?:la\s+tecla\s+)?", "press "),
    (r"^(?:[aá]bre(?:me)?|abrir)\s+(?:(?:la|el)\s+(?:aplicaci[oó]n|carpeta)\s+(?:de\s+)?|(?:las?|los|el|mi)\s+)?", "open "),
    (r"^(?:ve|vete|ir|navega|cambia)\s+(?:a|al)\s+", "go to "),
))
KEYS_ES = {"comando": "cmd", "opcion": "option", "mayuscula": "shift", "mayusculas": "shift", "espacio": "space", "retorno": "return"}


def english(s: str) -> str:
    """"abre la aplicación Claude" -> "open Claude"; the rest of the words are his own and stay as said."""
    for pattern, said in _SPANISH:
        if pattern.match(s):
            return pattern.sub(said, s, count=1)
    return s


def key_words(words: list[str]) -> list[str]:
    return [KEYS_ES.get(fold(w).lower(), w) for w in words]


# ------------------------------------------------------------------ a search said out loud
SEARCH_PAGES = {"google": "https://www.google.com/search?q=", "youtube": "https://www.youtube.com/results?search_query=",
                "amazon": "https://www.amazon.com/s?k="}
_SITE = "google|youtube|amazon"
_SEARCHES = tuple(re.compile(p, re.IGNORECASE) for p in (
    rf"^(?:on|in|en)\s+(?P<site>{_SITE}),?\s+(?:search|look up|find|busca(?:r)?)\s+(?:for\s+)?(?P<q>.+)$",
    rf"^(?:search|look up|find)\s+(?:on\s+|in\s+)?(?P<site>{_SITE})\s+for\s+(?P<q>.+)$",
    rf"^(?:search|look up|find)\s+(?:for\s+)?(?P<q>.+?)\s+(?:on|in)\s+(?P<site>{_SITE})$",
    r"^(?P<site>google)\s+(?P<q>.+)$",
    rf"^busca(?:r)?\s+(?P<q>.+?)\s+en\s+(?P<site>{_SITE})$",
    rf"^busca(?:r)?\s+en\s+(?P<site>{_SITE})\s+(?P<q>.+)$",
))
_PLAIN = re.compile(r"^search\s+for\s+(?P<q>.+)$", re.IGNORECASE)  # in a browser: its own page of results
_MORE = re.compile(r"\b(?:and|then|y|luego)\s+(?:then\s+)?(?:book|buy|order|send|email|text|call|open|click|type|press|play|add|pay|reserve|download|save|print"
                   r"|delete|post|share|message|log|sign|compra|reserva|env[ií]a|llama|abre|paga|descarga|guarda|imprime|borra|elimina|publica|comparte)\b", re.IGNORECASE)
_PRONOUN = re.compile(r"^(?:it|this|that|them|something|eso|esto|algo)\b", re.IGNORECASE)
MAX_QUERY_WORDS = 10
_ASKING_FOR = re.compile(r"^(?:(?:me|us)\s+(?:algo\s+de|unos?|unas?)|(?:(?:me|us)\s+)?(?:some|an?|any)|me|us)(?:\s+|$)", re.IGNORECASE)  # "find me some X" asks for X


def asked_for(q: str) -> str:
    """"me some classic" -> "classic": the words he searches for, as said."""
    return _ASKING_FOR.sub("", q.strip(), count=1)


def _query(q: str) -> str | None:
    """His words as they go after `?q=`, or None when they read as more than a search."""
    q = asked_for(q)
    words = q.strip(" ?,.!").split()
    if not 0 < len(words) <= MAX_QUERY_WORDS or len(q) > 80 or _MORE.search(q) or _PRONOUN.match(q.strip()) or not q.isprintable() or ";" in q:
        return None
    return "+".join(quote(w, safe=".,'-") for w in words)


_RESULTS = tuple(SEARCH_PAGES.values())


def is_search(intent) -> bool:
    """The Mac opens a results page: his words may still go on, so it runs on the final text only."""
    return any(i.kind == "open" and i.text.startswith(_RESULTS) for i in (intent, *intent.parts))


def last_search(lines: Sequence[str]) -> tuple[str, str] | None:
    """The site and the words of a search when it is the last thing that ran: ("youtube", "classic")."""
    url = lines[-1].removeprefix("open ").strip('"') if lines and lines[-1].startswith("open ") else ""
    return next(((site, unquote_plus(url[len(page) :])) for site, page in SEARCH_PAGES.items() if url.startswith(page)), None)


def search(s: str, app: str | None) -> str | None:
    """The address of the results page his words ask for, or None. Plain "search for X" needs a browser in front."""
    found = next((m for p in _SEARCHES if (m := p.match(s))), None)
    if found is None and words_of(app) & WEB:
        found = _PLAIN.match(s)
    query = found and _query(found["q"])
    if not query:
        return None
    site = (found.groupdict().get("site") or "google").lower()
    return SEARCH_PAGES[site] + query


# ------------------------------------------------------------------ a site's own keys and search: the page's title says which site is open
SITE_KEYS = {"youtube": (
    _row(r"(?:go |make it |put it |enter |exit |leave |toggle )?(?:full ?screen|pantalla completa)(?: mode)?", "f", (), WEB),
    _row(r"(?:skip|jump) (?:ahead|forward)(?: (?:10|ten) seconds)?|(?:skip|jump|fast forward|forward) (?:10|ten) seconds|fast forward|forward|adelanta(?:r)?", "l", (), WEB),
    _row(r"rewind|skip back|(?:rewind|skip back|(?:go )?back) (?:10|ten) seconds|back a bit|atrasa(?:r)?", "j", (), WEB),
    _row(r"(?:play )?(?:the )?next video|siguiente video|next", "shift+n", (), WEB),
)}
_TITLE_PART = re.compile(r"\s+[-|–—]\s+")
_BROWSER_NAMES = WEB | {"google", "microsoft"}


def site(app: str | None, title: str | None) -> str | None:
    """The site a browser's page is, by its title ("Song - YouTube - Google Chrome"); None when it is not one we know."""
    parts = [p.strip().casefold() for p in _TITLE_PART.split(title or "")]
    at = max((i for i, p in enumerate(parts) if p in SITE_KEYS), default=None)
    ok = at is not None and (at == len(parts) - 1 or words_of(parts[at + 1]) <= _BROWSER_NAMES)  # only the browser's name, then its profile, may follow
    return parts[at] if ok and words_of(app) & WEB else None


def site_keys(low: str, where: str | None, table) -> tuple[str, ...] | None:
    """The page's own keys for a whole phrase; None while a text field has the keyboard, since the letters would be typed into it."""
    if where is None or any(el.get("focused") is True and el.get("role") in EDITABLE for el in table.elements.values()):
        return None
    found = next((r for r in SITE_KEYS[where] if r.phrase.fullmatch(low)), None)
    return found.keys if found else None


_BARE = re.compile(r"^(?P<verb>search|look up|find|busca(?:r)?)\s+(?:for\s+)?(?P<q>.+)$", re.IGNORECASE)
_THING = re.compile(r"(?:button|link|tab|menu|field|page|settings?|bar|icon|box|option|boton|enlace|pestana|campo|pagina|ajustes)s?$")  # a control of the page
_MINE = re.compile(r"(?:the|this|that|my|your|our|his|her)\s")


def _of_the_page(verb: str, q: str) -> bool:
    """"find the reply button", "find my last message": a thing he sees, no search."""
    low = fold(q).lower().strip(" ?,.!")
    return bool(_THING.search(low)) or (verb.lower() == "find" and _MINE.match(low) is not None)


def site_search(s: str, where: str | None) -> str | None:
    """"search lofi" on a page of a site with its own search: that site's results, not Google's."""
    found = _BARE.match(s)
    if where not in SEARCH_PAGES or not found or _found(fold(s).lower()) or any(p.match(s) for p in _SEARCHES) or _of_the_page(found["verb"], found["q"]):
        return None
    query = _query(found["q"])
    return SEARCH_PAGES[where] + query if query else None


def on_site(low: str, said: str, app: str | None, table) -> tuple[str, ...] | str | None:
    """On a known site's page: the keys of what he said (`low` is folded, `said` is his own words), or the address of its results."""
    where = site(app, table.title if table is not None else None)
    return site_keys(low, where, table) or site_search(said, where)
