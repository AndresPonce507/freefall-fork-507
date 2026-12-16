"""What a long name or a page title says to the offline guard: a headline that runs, or a command and a page that ask him."""
from __future__ import annotations

import re

from .words import (
    ACTS,
    AMBIG,
    ASKS_YOU,
    AUTO,
    CANCELS,
    CONFIRM,
    CONTENT,
    CURRENCY,
    DEALS,
    FOREVER,
    HELD,
    IMPERATIVES,
    LEAD_IN,
    PAGE,
    PUSH,
    TITLE_OK,
    held,
    norm,
    session_out,
    words_of,
)

OPEN = LEAD_IN | frozenset({"go", "ahead", "feel", "free", "i", "m", "d", "ll", "would", "like", "want", "need", "ready", "time", "click", "tap", "press", "may", "could",
                            "should", "must", "s", "adelante", "puedes", "puede", "quiero", "quieres", "deseo", "listo", "lista", "para", "favor", "por", "ya", "ahora",
                            "cuando", "quieras", "estes", "haz", "clic", "pulsa", "toca", "when", "finish", "done", "next", "almost", "step"})  # what opens a command or an invitation, so a verb after only these is said to him
OPENINGS = frozenset({"go ahead", "feel free", "i would", "i d", "i want", "i need", "you can", "you may", "you could", "you should", "you must", "you will",
                      "let s", "ready to", "time to", "click to", "tap to", "listo para", "lista para", "we can", "we ll"})
OPENERS = frozenset({"adelante", "puedes", "puede", "quiero", "quieres", "deseo", "lets", "please", "favor"})
STEPS = CONFIRM | frozenset({"make", "finish", "do", "put", "haz", "hacer", "hago", "pide", "pedir", "realiza", "tramita", "tramitar", "finaliza",
                               "close", "empty", "claim", "cerrar", "cierra", "vaciar", "vacia", "reclamar", "reclama"})
# Whatever comes before it: a shut down or restart of a device, or a yes to terms. "Apple to restart production" is news.
ENDS_IT = re.compile(r"\b(?:shut ?down|restart|reboot|power off|apag(?:ar|a|ue)|reinici(?:ar|a|e))(?: (?:this|your|the|my|it|and|tu|su|la|el|esta|este|mi))* ?"
                     r"(?:mac|macbook|computer|device|pc|laptop|system|machine|now|ahora|computadora|equipo|dispositivo|sistema|ordenador|$)"
                     r"|\b(?:agree|acepto|aceptar|acepta)(?: \w+){0,4} (?:terms|conditions|policy|agreement|deal|order|terminos|condiciones|politica|acuerdo|pedido)\b")
QUESTIONS = frozenset({"how", "why", "what", "when", "who", "como", "que", "cuando", "quien"})
NOT_TITLE = ASKS_YOU | frozenset({"not", "about", "we", "let", "us", "now", "ahora", "please", "just", "if",
                                     "pay", "buy", "purchase", "post", "order", "transfer", "pagar", "comprar", "publicar", "pedir", "transferir"})  # "How to pay for it all in one step" may do it
# A page whose title is one of these ends in a Yes; "Deploy dashboard fix" and "Order flow redesign" are chats, not pages.
PAGES = re.compile(r"i agree|sign (?:in|up|on|here|document|contract|form)|deploy|merge pull request|trade|gift card|invite (?:people|members|teammates|others|friends|users|team)"
                   r"|book (?:a|an|your|now)\b.*|order (?:summary|confirmation|confirmed|details|status|total|placed|receipt|review|\d+)\b.*|(?:thank you for )?(?:your|the) order|order \d+")
STEP_TITLES = frozenset({"confirm", "approve", "place", "agree", "authorize", "authorise", "accept", "submit", "grant", "allow", "bid", "uninstall", "install", "reset", "revoke",
                         "redeem", "unsubscribe", "upgrade", "withdrawal", "rent", "swap", "stake", "invest", "sell", "confirmar", "aprobar", "aceptar", "autorizar", "firmar",
                         "vender", "invertir", "alquilar", "pujar", "desinstalar", "revocar", "instalar"})


def _every(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", norm(text))


def page_holds(title: str) -> bool:
    """Money, booking, log-out or trash in a page's title, or a page that ends in a Yes: a click there waits for him."""
    tokens = _every(title)
    short_step = 0 < len(tokens) <= 3 and tokens[0] in STEP_TITLES
    return held(words_of([title]), PAGE) or confirm_page(title) or session_out([title]) or short_step or bool(PAGES.fullmatch(" ".join(tokens)))


def confirm_page(title: str) -> bool:
    """"Confirm your order", "Approve transaction": a page where one more Yes pays or signs."""
    words = words_of([title])
    return bool(words & CONFIRM and words & DEALS)


def _invites(every: list[str]) -> bool:
    """"Go ahead and ...", "I would like to ...", "Puedes ...": a sentence that tells him to do something."""
    return bool(every) and (every[0] in OPENERS or " ".join(every[:2]) in OPENINGS)


def _ordered(every: list[str]) -> bool:
    """"Place the order", "Haz el pedido": a step word up to three words before an order, payment, booking, purchase or contract."""
    deals = DEALS | AMBIG
    return any(t.removesuffix("s") in deals and STEPS & set(every[max(0, i - 3): i]) for i, t in enumerate(every))


def _bare_act(every: list[str]) -> bool:
    """"Go ahead and install ...": a restart, install or rent with nobody but the opening before it is said to him, not news about somebody else."""
    acts = ACTS - {"continue", "continuar"} if CONTENT & set(every) else ACTS  # "Continue watching ..." is a show
    return any(t in acts and all(w in OPEN for w in every[:i]) for i, t in enumerate(every))


def told_to_act(names: list[str]) -> bool:
    """"Finalize my contract", "Adelante, reinicia ahora": three words or more that tell him to close a deal, install, rent or restart."""
    return any(len(e := _every(n)) >= 3 and (_ordered(e) or _bare_act(e) or ENDS_IT.search(" ".join(e))) for n in names)


def _plain(name: str, things: frozenset[str] = frozenset()) -> bool:
    """No risky word but one a title often holds (and `things`); no send, delete, forever, "book now" or sum of money."""
    if any(re.search("[a-z]", w) and not w.isascii() for w in re.findall(r"[^\W\d_]+", norm(name))):
        return False  # Latin and other letters in one word: "Sеnd" only looks like a title
    risk, ok = words_of([name]) - things, TITLE_OK | ACTS
    push = risk & PUSH and risk & ok  # "Book now - 320 reviews"; "Now That's What I Call Music" is a name
    return not (risk - ok) & HELD and not push and not risk & (AUTO | CANCELS | FOREVER) and not CURRENCY.search(name)


def _how_to(name: str, every: list[str], tokens: list[str]) -> bool:
    """Four words or more that open on how, why, what, who, when (cómo, por qué...): a title that may hold a step word ("How to cancel any
    subscription"), if nothing is said to him, no price, and what follows a question mark or a comma is plain."""
    opens = every[:1] and every[0] in QUESTIONS or every[:2] == ["por", "que"]
    rest = re.split(r"[?!:;.,]", norm(name))[1:]
    return bool(opens and len(tokens) >= 4 and not set(every) & NOT_TITLE and not CURRENCY.search(name) and all(_plain(s) for s in rest))


def _sentence(name: str, every: list[str], tokens: list[str], things: frozenset[str]) -> bool:
    starts = set(re.findall(r"[?!:.,;&–—-]\s*([a-z0-9]+)", norm(name))) | set(every[:1]) | set(tokens[:1])  # "Your order has shipped" is a sentence; "Place your order" is not
    asked = {w for i, w in enumerate(every) if (i < 2 or every[i - 1] in LEAD_IN) and every[i + 1: i + 2] != ["of"]} | starts  # "Quick order", "and order", "? Book"
    things = frozenset() if _invites(every) else things - asked
    says = ASKS_YOU & (set(tokens) - starts)
    return len(tokens) >= 6 and not held(starts & (words_of([name]) - things), HELD | IMPERATIVES) and not says and _plain(name, things)


def is_headline(name: str, things: frozenset[str] = AMBIG) -> bool:
    """A title where an order or a call is a thing: a how-to, or six words or more that open on no risky word, hold no price and say nothing to him."""
    every = _every(name)
    tokens = [t for t in every if len(t) > 1]
    if not tokens or told_to_act([name]) or session_out([name]):
        return False
    return _how_to(name, every, tokens) or _sentence(name, every, tokens, things)


def is_content(name: str, things: frozenset[str] = frozenset()) -> bool:
    """A headline or video title: a content word or a long sentence, and no risky word but one a title often holds
    (`things` only where the click lands on a listed link: at a bare point every word is a step)."""
    return bool(words_of([name]) & CONTENT) and _plain(name) or is_headline(name, things)
