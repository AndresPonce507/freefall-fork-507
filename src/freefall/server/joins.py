"""Which request his words belong to, and which words are the command (design: one command at a time).

A command of his own replaces the request before it. His words join it only when they cannot stand alone: the request
was cut short, the words correct it, answer a question it asked, or plainly go on from it. A request never has more than
MAX_JOINED utterances. A sentence of his own before an exact scroll command ("do you want more kids just so scroll
down") is not part of any request: the command alone is heard.
"""
from __future__ import annotations

import re
from dataclasses import replace

from .. import instant, reflex
from . import listen
from .early import words

MAX_JOINED = 2
MIN_BEFORE = 3  # words of his own sentence before an overheard command
MAX_COMMAND = 8  # words of such a command


def _set(text: str) -> frozenset[str]:
    return frozenset(text.split())


_VERBS = _set(
    "open go click press tap hit select choose pick toggle activate add scroll type write send reply search find look play show close delete "
    "remove create make put take tell ask read check turn switch save copy paste move drag zoom download upload email call text schedule set "
    "change start pause resume summarize fill submit log sign post share run launch quit stop let bring grab get give list rename print fix "
    "update book buy order pay forward archive mute enable disable edit insert abre abrir ve ir haz manda envía envia busca pon pone cierra "
    "escribe lee borra muestra cambia guarda copia pega dame dime llama"
)
_BACK = _set("it her him them")  # an order with one of these right after its verb goes on from the request before: "make it 3pm", "tell her I'll be late"
_AFTER = _set("so just now well anyway okay ok alright um uh")  # may sit right before an overheard command
_NOT_HIS = _set(  # a word that makes the command only a mention: "don't scroll down", "he said scroll down", "how do I scroll down"
    "not don never no stop wait cancel type say said says saying write wrote word words how why when if until because called tell told ask asked"
)
_SUBJECTS = _set(  # a short sentence that begins like this is not a noun that goes on from a request
    "i you we it he she they that this there what why how do did does is are was can could would should yes no not don let just so well oh ok okay um uh hey thanks please maybe actually"
)
_OPEN_END = re.compile(r"\b(?:to|the|a|an|my|of|how|me|where|and|in|on|at|for|with|say|saying|tell|ask|that|called|named|about|y|que|de|en|con|para)$", re.IGNORECASE)
_STARTS = re.compile(r"(?:and|then|to|with|in|on|at|for|saying|that|also|about|y|que|con|en|para|diciendo)\b", re.IGNORECASE)


def stands_alone(said: str) -> bool:
    """A command of its own: the Mac does it by itself, or it begins with a verb that asks for something."""
    heard = words(instant.without_fillers(said.strip()))
    verb = heard[:1] and heard[0] in _VERBS and not points_back(heard)
    return bool(instant.match(said) or listen.PRESSY.match(said) or verb)


def points_back(heard: tuple[str, ...]) -> bool:
    return bool(heard) and heard[0] in _VERBS and not _BACK.isdisjoint(heard[1:3])


def unfinished(text: str) -> bool:
    return _OPEN_END.search(text.strip(" .,!?")) is not None or listen.cut_off(text)


def continues(said: str) -> bool:
    """Plainly goes on from a request: "and go to bbc.com", "saying I'll be late", or a bare noun or amount ("Maria", "five minutes")."""
    w = words(said)
    return bool(w) and (_STARTS.match(said.strip()) is not None or points_back(w) or (len(w) <= 3 and w[0] not in _SUBJECTS and not stands_alone(said)))


def near(r: listen.Request, t0: float, fix: bool, busy: bool, join_s: float, goes_on: bool = False) -> bool:
    """While the task runs, a correction or words that plainly go on join at any time, other words a pause (join_s) after it began.
    After it ended: a correction FIX_S, and anything for a question it asked ANSWER_S (the mic is deaf while that is spoken)."""
    if busy:
        return fix or goes_on or t0 - r.started <= join_s
    if r.ended is None:
        return False
    asked = r.status == "asked"
    return t0 - r.ended <= (listen.ANSWER_S if asked else listen.FIX_S) and (fix or asked)


def joined(r: listen.Request, said: str, t0: float, busy: bool, join_s: float) -> listen.Request | None:
    """The request `said` goes on from, or None: it is a request of its own and replaces `r`.
    After MAX_JOINED utterances only a correction goes on, and it takes the place of the last one."""
    fix = listen.corrects(said)
    if not (fix or listen.show_joins(r.text, r.status == "asked", said)) or not near(r, t0, fix, busy, join_s, continues(said)):
        return None
    if r.joined >= MAX_JOINED:
        return replace(r, text=r.base or r.text, joined=1) if fix else None
    asked = r.status == "asked" and not stands_alone(said)
    return r if fix or asked or unfinished(r.text) or continues(said) else None


def chain(req: listen.Request | None, earlier: listen.Request | None) -> listen.Request | None:
    """`req` goes on from `earlier`: one more utterance, and the first one stays on record."""
    if req is not None and earlier is not None:
        req.base, req.joined = earlier.base or earlier.text, earlier.joined + 1
    return req


def _his_own(before: list[str]) -> bool:
    """A sentence of his, not a request to the Mac and not about the words themselves."""
    said = words(" ".join(before))
    return len(before) >= MIN_BEFORE and said[-1] in _AFTER and _NOT_HIS.isdisjoint(said) and _VERBS.isdisjoint(said)


def overheard(text: str, s) -> str:
    """"Do you want to have more kids just so scroll down" -> "so scroll down". Anything else stays as it was."""
    said = text.split()
    if instant.match(text) is not None:
        return text
    for i in range(max(MIN_BEFORE, len(said) - MAX_COMMAND), len(said)):
        command = " ".join(said[i:])
        intent = instant.match(listen.without_where(command), last_scroll=s.last_scroll, now=s.clock.now())
        if intent is not None:
            ok = "scroll" in command.lower() and intent.kind in ("scroll", "repeat") and not instant.keeps(command)
            return command if ok and _his_own(said[:i]) else text
    return text


def new_words(text: str, h, uid: str) -> str:
    """The ear keeps one utterance growing: "Scroll down a little bit" ran, then it says "Scroll down a little bit scroll down a little more".
    The words that ran are cut off with ";" so only the new ones are the request. Words that cannot stand alone ("and reply to Anna") stay with them."""
    parts, i = reflex.clauses(text), len(h.ran_words) - 1
    if h.uid != uid or i < 0 or i >= len(parts) or (h.owed and h.owed.index == i):
        return text
    ran, clause = h.ran_words[i], parts[i]
    if words(clause)[: len(ran)] != ran or len(words(clause)) == len(ran):
        return text
    cut = [m.end() for m in re.finditer(r"\w+", clause)][len(ran) - 1]
    rest = clause[cut:].strip(" ,.;")
    return "; ".join([*parts[:i], clause[:cut], rest, *parts[i + 1 :]]) if stands_alone(rest) else text
