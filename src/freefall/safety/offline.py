"""Offline guard (contract C10): what may run when no online checker answers.

Plain rules on the real names of what is pressed, typed into or opened, about
a millisecond each. With no checker, or one that is late, broken or silent,
anything that could send, pay, delete or run something asks, and anything the
guard cannot identify asks too. Names come from the app, so they are matched
as whole words, any case, accents and hidden characters ignored.
"""
from __future__ import annotations

import re
from collections.abc import Callable, Sequence

from ..act.keys import parse_combo
from ..commands import Command
from ..elements import ACTIONABLE, EDITABLE, ElementTable
from .addresses import ADDRESS, address_text, judge_address
from .documents import is_foreign_file
from .free_return import aside_search, free_return
from .titles import is_content, is_headline, page_holds, told_to_act
from .vaults import vault_verdict
from .verdict import Verdict
from .verdict import allow as _allow
from .verdict import ask as _ask
from .words import (
    AMBIG,
    ASKS,
    BINS,
    CHAT,
    CODE,
    CURRENCY,
    ENDS,
    IMPERATIVES,
    LINKS,
    LOGOUTS,
    MAKES,
    PANES,
    REVEALS,
    RISKY,
    SEARCHY,
    SECRET,
    SENSITIVE_APPS,
    SETTINGS_APPS,
    SHOWN,
    TERMINALS,
    acts,
    auto,
    bare_reveal,
    card,
    everyday,
    first_word,
    held,
    lookalike,
    norm,
    session_out,
    short,
    words_of,
)
from .words import compact as _compact

CONTENT_ROLES = {"AXRow", "AXCell", "AXStaticText"}  # more than 3 words there is content, not a control
LINE_BREAK = re.compile(r"[\r\n]")
# Typed text reaches the app as key events: these press Return, Escape, Tab or an arrow, not a letter.
PRESSES = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\uf700-\uf8ff]")
NOTE_KEYS = re.compile(r"[\r\n\t]")  # in a document body of a note app these only make a new line or a tab
NOTE_APPS = frozenset({"notes", "notas", "textedit", "pages", "microsoftword", "stickies"})  # Return is a new line here
MODS = {"cmd", "shift", "option", "control"}
SEND_COMBOS = ({"cmd", "shift", "d"},)  # Mail's Send: the menu may not be known yet when it is pressed
# Log Out and Empty Trash: no menu item is needed to know what these keys do
END_COMBOS = ({"cmd", "shift", "q"}, {"cmd", "shift", "option", "q"}, {"cmd", "shift", "delete"},
              {"cmd", "shift", "option", "delete"})
SCRIPT_FILE = re.compile(r"\.(command|terminal|sh|zsh|scpt|workflow|tool|app|pkg|jar|fileloc|inetloc|mobileconfig|prefpane)\W*$")
PRESSABLE = ACTIONABLE - EDITABLE
UNKNOWN = {"role": "AXUnknown"}  # a field the list does not show
SEARCH_ROLES = {"AXSearchField", "AXTextField", "AXComboBox"}
AREA_SEARCH = re.compile(r"\W*(search|buscar|busca|q|query|search google or type a url|search or type a url|buscar en google o escribir una url)\W*")  # a text area that is a search box
SEARCH_WORDS = SEARCHY | {"busca"}
NOT_SEARCH = RISKY | ASKS | {"message", "comment", "mensaje", "comentario", "command", "commands", "comando", "comandos", "reply", "responder"}  # also sends, pays, posts or runs
QUERY = re.compile(r"\W*(q|query|what do you want to play|que quieres reproducir)\W*")  # a box named q is a search; a "Q&A" box is not
SCHEME = re.compile(r"\W*(javascript|data|file|vbscript|blob|about|view-source|chrome|chrome-extension|devtools|filesystem|ftp|mailto|tel|sms)\s*:")  # typed as words
LABELS = ("title", "label", "placeholder")


BROWSERS = frozenset({"safari", "googlechrome", "chrome", "firefox", "arc", "microsoftedge", "bravebrowser", "brave", "opera", "vivaldi"})

SIGN_IN = re.compile(r"\bsign\W*in\b")  # a sign-in button is not the word sign


def _strings(el: dict, keys: tuple[str, ...]) -> list[str]:
    return [v for k in keys if isinstance(v := el.get(k), str) and v.strip()]


def _labels(el: dict) -> list[str]:
    """What a person reads on the element; an editable field's value is his own text."""
    return _strings(el, LABELS if el.get("role") in EDITABLE else (*LABELS, "value"))


OCR_SWAPS = (str.maketrans("01|358", "ollesb"), str.maketrans("01|358", "oiiesb"))  # what the fast reader mixes up


def _long_text(el: dict, name: str) -> bool:
    """A long text is content, not a control: a row's words past three, a link's headline (a read word may be a button)."""
    if session_out([name]):  # a log-out sentence is a control however long it is
        return False
    if el.get("role") == "AXLink":
        return is_headline(name)
    return el.get("role") in CONTENT_ROLES and el.get("read") is not True and not short(name)


def _readable(el: dict) -> list[str]:
    labels = [n for n in _labels(el) if not _long_text(el, n)]
    if el.get("read") is True:  # a misread "De1ete" is still Delete
        labels += [n.translate(t) for n in labels if any(c.isalpha() for c in n) for t in OCR_SWAPS]
    return labels


def _by_words(el: dict, labels: list[str], ids: list[str], title: str = "", listed: bool = True) -> Verdict | None:
    labels = [n for n in labels if not everyday(n, listed)]
    words = words_of([SIGN_IN.sub("signin", norm(n)) for n in labels + ids])
    if words & RISKY or {first_word(n) for n in labels} & IMPERATIVES or any(CURRENCY.search(n) and short(n) for n in labels) or acts(words) or "empty" in words and (words | words_of([title])) & BINS:
        return _ask("its name says it could send, pay, delete or confirm", auto(labels + ids))
    if words & LOGOUTS or session_out(labels + ids) or el.get("role") == "AXMenuItem" and words & ENDS or told_to_act(labels) or el.get("role") in ("AXSwitch", "AXCheckBox") and words & LINKS:
        return _ask("it logs out, restarts, shuts down, empties the trash or cuts the Wi-Fi or Bluetooth link")
    if words & (REVEALS if el.get("role") in EDITABLE else REVEALS | MAKES) and held(words, SHOWN) or bare_reveal(labels, title):
        return _ask("it shows, copies or exports a password, key or token")
    return None


def _judge(el: dict, named: bool = True, title: str = "", listed: bool = True) -> Verdict | None:
    if named and not _labels(el):
        return _ask("it has no name, so it cannot be told what it does")
    labels, ids = _readable(el), _strings(el, ("id",))
    if lookalike(labels + ids):
        return _ask("its name has letters the guard cannot read, so it may not say what it does")
    return _by_words(el, labels, ids, title, listed)


def _stacked(el: dict, table: ElementTable | None) -> list[dict]:
    """The read words in one block with a read word: a button label may wrap over lines, each read apart."""
    if el.get("read") is not True or table is None:
        return []
    words = [e for e in table.elements.values() if e.get("read") is True]
    block = [el]
    for a in block:  # grows as it is walked: a word joins when it overlaps one in the block and is less than a line away
        block += [e for e in words if e not in block and e["x"] < a["x"] + a["w"] and a["x"] < e["x"] + e["w"]
                  and e["y"] < a["y"] + 2 * a["h"] and a["y"] < e["y"] + e["h"] + a["h"]]
    return block[1:]


def _judged(el: dict, table: ElementTable | None, named: bool = True) -> Verdict | None:
    title = table.title if table else ""
    return _judge(el, named, title) or next((v for e in _stacked(el, table) if (v := _judge(e, named=False, title=title))), None)


def _smallest(els: list[dict]) -> list[dict]:
    least = min((e["w"] * e["h"] for e in els), default=0)
    return [e for e in els if e["w"] * e["h"] == least]


def _hits(table: ElementTable | None, x: int, y: int) -> list[dict]:
    return [e for e in (table.elements.values() if table else ())
            if e["x"] <= x < e["x"] + e["w"] and e["y"] <= y < e["y"] + e["h"]]


def ends_verdict(cmd: Command, table: ElementTable | None) -> Verdict | None:
    """Log Out, Restart, Shut Down and Empty Trash menu items ask, whatever a checker scores."""
    if cmd.verb == "el_press":
        els = [cmd.args.get("element") or {}]
    elif cmd.verb in ("click", "double"):
        els = _hits(table, cmd.args["x"], cmd.args["y"])
    else:
        return None
    if any(e.get("role") == "AXMenuItem" and words_of(_labels(e)) & ENDS for e in els):
        return _ask("it logs out, restarts, shuts down or empties the trash")
    return None


def _listed(hits: list[dict], table: ElementTable | None, named: bool = True) -> Verdict:
    # The smallest actionable element decides; the smallest of all may only add a risky name.
    for el in _smallest([e for e in hits if e.get("role") in ACTIONABLE]) or _smallest(hits):
        if v := _judged(el, table, named):
            return v
    return next((v for el in _smallest(hits) if (v := _judged(el, table, named=False))), _allow())


def _at(table: ElementTable | None, x: int, y: int, name: str | None = None, auto: bool = False) -> Verdict:
    """A click's verdict: the listed element decides; the name Claude gave (stricter, as a menu item) only adds caution,
    and stands in for a listed element with no name."""
    hits = [e for e in _hits(table, x, y) if not name or _labels(e) or _strings(e, ("id",))]  # an icon-only button's id is still read
    link = AMBIG if any(e.get("role") == "AXLink" for e in hits) else frozenset()
    given = _judge({"role": "AXMenuItem", "title": name, "read": True}, listed=False) if name and not is_content(name, link) else None
    if not hits:
        reason = "nothing listed at that point, so it cannot be told what is there"
        return given or (_allow() if name else _ask(reason, auto))
    v = _listed(hits, table, named=not name)
    if given is None:
        return v
    if v.action == "allow":
        return given
    v.auto = v.auto and given.auto
    return v


def _terminal(app: str | None) -> bool:
    return bool(app) and any(t in _compact(app) for t in TERMINALS)


def _shell(app: str | None, field: dict | None) -> bool:
    """A terminal, or a code editor's terminal panel; a field there with no name counts too, so no countdown."""
    names = _compact(" ".join(_strings(field or {}, (*LABELS, "id"))))
    return _terminal(app) or _compact(app or "") in CODE and (not names or "terminal" in names)


def _settings(app: str | None, table: ElementTable | None) -> Verdict | None:
    """In System Settings a press or click asks unless the pane is an everyday one; an empty or unknown title asks."""
    locked = _compact(app or "") in SETTINGS_APPS and _compact(table.title if table else "") not in PANES
    return _ask("it may change a privacy or security setting") if locked else None


def _fields(cmd: Command | None, table: ElementTable | None) -> list[dict]:
    """Where a plain `type` or Return may land after `cmd`: the field just focused, pressed or typed into; a click puts
    the cursor where he clicked, whatever the list says, and a name stands for a field; Tab moves it somewhere unlisted."""
    if cmd is None:
        return []
    if cmd.verb in ("el_focus", "el_press", "el_type"):
        return [cmd.args["element"]] if cmd.args.get("element") else []
    if cmd.verb in ("click", "double"):
        name = cmd.args.get("name")
        at = _smallest([e for e in _hits(table, cmd.args["x"], cmd.args["y"]) if not name or e.get("role") in EDITABLE])
        return at + ([{"role": "AXTextField", "title": name, "given": True}] if name else []) or [UNKNOWN]
    return [UNKNOWN] if cmd.verb == "press" and plain_keys(cmd.args["keys"]) <= {"tab", "shift"} else []


def _focused(table: ElementTable | None) -> dict | None:
    return next((e for e in (table.elements.values() if table else ()) if e.get("focused")), None)


def _calm(e: dict) -> bool:
    return not _judge(e, named=False)


def _current(after: Command | None, table: ElementTable | None, app: str | None = None) -> list[dict | None]:
    """What a plain `type`, Return or Space may act on: the fields `after` names and the one the newest list
    shows the cursor in (a focus that did not take leaves it there), so a rule must hold for all of them.
    With `app` (a Return): a cursor in the page or in a search box's own suggestion rows is no second place."""
    placed, focus = _fields(after, table), _focused(table)
    quiet = lambda e: _calm(e) and not _holds([e], app, table)
    if focus and app is not None and placed and all(_is_search(f, app) and not f.get("given") and aside_search(focus, f, quiet) for f in placed):
        focus = None
    return [*placed, *filter(None, [focus])] or [None]


def _secret(el: dict) -> bool:
    return "secure" in str(el.get("role")).casefold() or bool(words_of(_strings(el, (*LABELS, "id"))) & SECRET)


def _is_search(el: dict, app: str | None = None) -> bool:
    names, every = _strings(el, LABELS) or _strings(el, ("id",)), _strings(el, (*LABELS, "id"))  # the id names the box only when nothing is shown
    if el.get("role") == "AXTextArea":  # only a plain search name, in a browser
        named = _compact(app or "") in BROWSERS and bool(names) and all(AREA_SEARCH.fullmatch(norm(n)) for n in names)
    else:
        hit = words_of(names) & SEARCH_WORDS or any(QUERY.fullmatch(norm(n)) for n in names)
        named = el.get("role") == "AXSearchField" or (el.get("role") in SEARCH_ROLES and hit)
    return bool(named) and not words_of(every) & NOT_SEARCH and not lookalike(every)  # "sеnd" with a Cyrillic е is not told apart


def readback_verdict(cmd: Command, table: ElementTable | None) -> Verdict | None:
    """Reading the draft aloud: never a secure field or a field named for a secret (a card number, a code, a password)."""
    focus = _focused(table) if cmd.verb == "readback" else None
    return Verdict("deny", "a private field is focused") if focus and _secret(focus) else None


def _on_element(cmd: Command, app, table, after) -> Verdict:
    v = _judged(cmd.args.get("element") or {}, table) or _settings(app, table) or _allow()
    v.auto = v.auto and not _holds([], app, table)  # a send or delete on a money, booking or log-out page waits for his Yes
    return v


def _on_click(cmd: Command, app, table, after) -> Verdict:
    v = _at(table, cmd.args["x"], cmd.args["y"], cmd.args.get("name"), auto=True)
    v = _settings(app, table) or v if v.action == "allow" else v
    v.auto = v.auto and not _holds([], app, table)  # a click that could confirm, on a money, booking or log-out page, waits for his Yes
    return v


def _on_drag(cmd: Command, app, table, after) -> Verdict:
    a = cmd.args
    return next((v for v in (_at(table, a["x1"], a["y1"]), _at(table, a["x2"], a["y2"])) if v.action != "allow"),
                _settings(app, table) or _allow())


def _on_mouse_hold(cmd: Command, app, table, after) -> Verdict:
    return _ask("a button press where the pointer is, and nothing says what is there")


def _holds(fields: list[dict | None], app: str | None, table: ElementTable | None) -> bool:
    """Money, a secret or a log-out in the field, the click name or the app, or money, booking, log-out or trash in the page's title: it waits for him."""
    texts = [t for f in fields if f for t in _strings(f, (*LABELS, "id", "value"))] + [app or ""]
    title = table is not None and page_holds(table.title)  # an empty list is falsy, its title still counts
    return held(words_of(texts)) or title or any(f and _secret(f) for f in fields)  # but a title holds money, booking, log-out and trash words only


def _free(field: dict, keys: set[str], app: str | None, table: ElementTable | None) -> bool:
    """A Return that only adds a line, an item or a name (free_return.py): a secret or risky field, money in its label, the app or the title ask."""
    return bool(table) and _calm(field) and not _holds([{**field, "value": None}], app, table) and free_return(field, keys, _compact(app or ""), table, _calm)


def _return_verdict(field: dict | None, app: str | None, why: str = "Return can send or confirm", held: bool = False,
                    keys: set[str] = frozenset({"return"}), table: ElementTable | None = None) -> Verdict | None:
    """What a Return does in this field: None when it only runs a search, opens an address or adds a line."""
    if field and _is_search(field, app) and not _terminal(app) and not (held and field.get("given")):
        return None
    if field and not _shell(app, field) and _free(field, keys, app, table):
        return None
    return _ask(why, not held and not _shell(app, field))


def _new_line(field: dict | None, table: ElementTable | None, app: str | None) -> bool:
    """A document body (a tall text area, no message box) in a note app, where Return is only a new line."""
    return bool(field and table and field.get("role") == "AXTextArea" and field["h"] * 4 >= table.height
                and _compact(app or "") in NOTE_APPS and not words_of(_strings(field, (*LABELS, "id"))) & CHAT)


def opens_bar(cmd: Command | None) -> bool:
    """cmd+t and cmd+l: in a browser the cursor is then in the address bar."""
    return bool(cmd and cmd.verb == "press" and plain_keys(cmd.args["keys"]) in ({"cmd", "t"}, {"cmd", "l"}))


def _bar_return(keys: set[str], app: str | None, after: Command | None) -> Verdict | None:
    """Return after cmd+t or cmd+l and one `type` the client says went into a search field of a browser: opens an address or runs a search."""
    into = after.args.get("into") or {} if after and after.verb == "type" else {}
    if keys != {"return"} or _compact(app or "") not in BROWSERS or not _is_search(into, app):
        return None
    text = after.args["text"]
    return address_text(text) or (_ask("it runs a command, not a search") if SCHEME.match(norm(text)) else _allow())


def typing_verdict(cmd: Command, *, app: str | None, table: ElementTable | None, after: Command | None) -> Verdict | None:
    """Rules for typed text that hold whatever any checker says: secret fields are refused, and a character
    that presses a key is judged like that key (a line break like Return)."""
    fields = [cmd.args["element"]] if cmd.verb == "el_type" and cmd.args.get("element") else _current(after, table)
    if any(f and _secret(f) for f in fields):
        return Verdict("deny", "it is a secret field: he types those himself", backend="offline")
    if lookalike([n for f in fields if f for n in _strings(f, (*LABELS, "id"))]):
        return _ask("the field's name has letters the guard cannot read, so it may be a secret field")
    if UNKNOWN in fields and table is not None and any(_secret(e) for e in table.elements.values() if e.get("role") in EDITABLE):
        return _ask("Tab may have moved into a secret field")
    text = cmd.args.get("text", "")
    if address := _compact(app or "") in BROWSERS and opens_bar(after) and address_text(text):
        return None if address.action == "allow" else address
    if cmd.verb == "type" and any(c.isspace() for c in text) and (v := _space([f for f in fields if f != UNKNOWN or after.verb == "press"], app, table)):  # a click leaves the cursor in a field
        return v
    if not PRESSES.search(text):
        return None
    if all(_new_line(f, table, app) for f in fields) and not PRESSES.search(NOTE_KEYS.sub("", text)):
        return None
    if PRESSES.search(LINE_BREAK.sub("", text)):
        return _ask("typed text that presses a key (Tab, Escape or another) can send or confirm")
    why, held = "multiline text presses Return, which can send or confirm", _holds(fields, app, table)
    return next((v for f in fields if (v := _return_verdict(f, app, why, held, table=table))), None)


def _on_type(cmd: Command, app, table, after) -> Verdict:
    if v := typing_verdict(cmd, app=app, table=table, after=after):
        return v
    if _terminal(app):
        return _ask("typing into a terminal or script editor")
    return _ask("it looks like a card number") if card(cmd.args.get("text", "")) else _allow()


def plain_keys(keys: Sequence[str]) -> set[str]:
    """The keys with right-hand modifiers read as the left-hand ones."""
    return {k.removeprefix("right") if k != "right" else k for k in keys}


def _fires(combo: set[str], keys: set[str]) -> bool:
    """Every key pressed fires with all the modifiers down (fn changes no shortcut): `combo` fires when its modifiers are the pressed ones and its keys are among them."""
    return bool(combo) and combo & MODS == keys & MODS and combo - {"fn"} <= keys


def fired_names(keys: set[str], menu: Sequence[dict]) -> list[str]:
    """The names of the enabled menu items whose shortcut `keys` press."""
    return [str((i.get("path") or [""])[-1]) for i in menu if i.get("enabled") is not False and isinstance(i.get("keys"), str)
            and _fires(plain_keys(parse_combo(i["keys"]) or ()), keys)]


def menu_verdict(cmd: Command, menu: Sequence[dict]) -> Verdict | None:
    """A combo does what the enabled menu item with the same keys does, so it is judged by that item's name."""
    if cmd.verb != "press":
        return None
    return next((v for n in fired_names(plain_keys(cmd.args["keys"]), menu) if (v := judge_name(n))), None)


def _menu_key(title: str) -> str:
    """Case, spacing and a trailing ellipsis do not matter: the same reading as the client's menu run."""
    return " ".join(title.lower().split()).removesuffix("…").removesuffix("...").strip()


def _takes_back(title: str) -> bool:
    """The app's own "Undo Send" or "Deshacer enviar": Undo first, then a few plain words and no "and" or "then" that adds another act."""
    first, *rest = _menu_key(title).split() or [""]
    return first in ("undo", "deshacer") and len(rest) <= 3 and all(w.isalpha() and w not in ("and", "then", "y") for w in rest)


def judge_name(title: str) -> Verdict | None:
    """The one reading of a menu item's name: pressed combos, menu runs and the reflex all use it. An Undo item only takes back, so it runs at once."""
    if _takes_back(title) and not lookalike([title]) and not words_of([title]) & ENDS:
        return None
    return _judge({"role": "AXMenuItem", "title": title})


def menu_run_verdict(cmd: Command, menu: Sequence[dict]) -> Verdict | None:
    """`menu "A > B"` presses the item the client finds by that path, so it is judged by every title on that
    item's real path in the menu snapshot; a path the snapshot does not hold asks, and the Apple menu is never run."""
    if cmd.verb != "menu_run":
        return None
    wanted = [_menu_key(p) for p in cmd.args["text"].split(">")]
    if wanted[0] == "apple":
        return Verdict("deny", "the Apple menu is never run by its path", backend="offline")
    paths = [[str(p) for p in i["path"]] for i in menu if isinstance(i.get("path"), list) and i["path"]
             and [_menu_key(str(p)) for p in i["path"]] == wanted]
    if not paths:
        return _ask("that menu item is not in the menu the guard has seen")
    return next((v for path in paths for t in path if (v := judge_name(t))), None)


def send_combo_verdict(cmd: Command) -> Verdict | None:
    """A shortcut that sends mail, logs out or empties the trash asks, whether or not the app's menu is known."""
    keys = plain_keys(cmd.args["keys"]) if cmd.verb == "press" else set()
    why = "sends the email" if any(_fires(c, keys) for c in SEND_COMBOS) else "logs out or empties the trash" if any(_fires(c, keys) for c in END_COMBOS) else ""
    return _ask(f"this shortcut {why}") if why else None


def _space(cur: list[dict | None], app: str | None, table: ElementTable | None) -> Verdict | None:
    """Space presses the focused button; after Tab nobody knows which."""
    if v := _settings(app, table):
        return v
    if UNKNOWN in cur:
        return _ask("Space presses the button Tab moved to", not _holds(cur, app, table))
    return next((v for f in cur if f and f.get("role") in PRESSABLE and (v := _judge(f))), None)


def _on_press(cmd: Command, app, table, after) -> Verdict:
    v = _press_verdict(cmd, app, table, after)
    if {"cmd", "return"} <= plain_keys(cmd.args["keys"]):  # cmd+Return is Gmail's Send: it waits for his Yes like the button does
        v.auto = False
    return v


def _press_verdict(cmd: Command, app, table, after) -> Verdict:
    if v := send_combo_verdict(cmd):
        return v
    keys = plain_keys(cmd.args["keys"])
    if "space" in keys and keys <= {"space", "shift"}:
        return _space(_current(after, table), app, table) or _allow()
    if "return" not in keys and not ({"control", "m"} <= keys or {"control", "j"} <= keys):  # control+m/j are Return
        return _allow()
    if v := _bar_return(keys, app, after):
        return v
    placed = _fields(after, table)  # where a focus, press, click or typed step put the cursor
    if any(f.get("role") not in EDITABLE and not _free(f, keys, app, table) for f in placed):
        return _ask("Return can send or confirm", not _holds(placed, app, table))  # where the cursor went is not known
    # The newest list has the last word: a focus that did not take leaves the cursor in the box it was in.
    fields = _current(after, table, app)
    if keys <= {"return", "shift"} and all(_new_line(f, table, app) for f in fields):  # a note body: a new line
        return _allow()
    held = _holds(fields, app, table)
    return next((v for f in fields if (v := _return_verdict(f, app, held=held, keys=keys, table=table))), None) or _allow()


def address_verdict(cmd: Command) -> Verdict | None:
    """A web address or mail link is judged by rule, whatever a checker scores."""
    m = ADDRESS.match(cmd.args["text"]) if cmd.verb == "open" else None
    v = m and judge_address(cmd.args["text"], m[1].lower())
    return v if v and v.action != "allow" else None


def _on_open(cmd: Command, app, table, after) -> Verdict:
    text = cmd.args["text"]
    if m := ADDRESS.match(text):
        return judge_address(text, m[1].lower())
    if SCRIPT_FILE.search(norm(text)) or is_foreign_file(text) or any(s in _compact(text) for s in SENSITIVE_APPS):
        return _ask("it opens a terminal, script, setting or password manager")
    return _allow()


_HANDLERS: dict[str, Callable[..., Verdict]] = {
    "el_press": _on_element, "click": _on_click, "double": _on_click, "drag": _on_drag, "hold": _on_mouse_hold,
    "type": _on_type, "el_type": _on_type, "press": _on_press, "open": _on_open,
}


def offline_verdict(cmd: Command, *, app: str | None, table: ElementTable | None, after: Command | None,
                    menu: Sequence[dict] = ()) -> Verdict:
    """`app`: the front app's name; `table`: the element list for the screen; `after`: the command just before;
    `menu`: the app's menu items with their shortcuts (C5)."""
    if v := vault_verdict(cmd, app, after) or menu_verdict(cmd, menu) or menu_run_verdict(cmd, menu):
        return v
    handler = _HANDLERS.get(cmd.verb)
    return handler(cmd, app, table, after) if handler else _allow()
