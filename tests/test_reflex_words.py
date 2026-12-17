"""The alias tables: everyday and Spanish names press their own control and nothing else."""

from freefall.elements import ElementTable
from freefall.reflex import _phrase, find
from freefall.reflex_words import ONE_WAY, SAME_THING
from freefall.safety.offline import judge_name

GUARDED = frozenset({"like", "subscribe", "share", "join", "leave", "end", "present", "record", "send", "delete", "unsubscribe", "discard", "post", "pay", "buy",
                     "report", "enviar", "envia", "manda", "mandar", "mandalo", "envialo", "borrar", "borra", "eliminar", "elimina", "compartir", "publicar", "descartar"})
SEEN = {"captions": "Subtitles/closed captions (c)", "salta el anuncio": "Skip Ads", "turn on shuffle": "Enable shuffle", "skip intro": "Skip Intro", "siguiente episodio": "Next Episode", "reenvia": "Forward",
        "responde": "Reply", "archiva": "Archive", "ve a la bandeja de entrada": "Inbox", "star this email": "Not starred", "open mom": "Mamá",
        "select everything": "Select All", "negrita": "Bold", "ve a descargas": "Downloads", "mute my mic": "Mute",
        "unmute myself": "Unmute", "raise hand": "Raise Hand", "rotate right": "Rotate Right", "fit to window": "Zoom to Fit", "mark as done": "Mark as Completed",
        "check spelling": "Spelling and Grammar", "hoy": "Today", "next page": "Next", "maximize this window": "Zoom",
        "show unread chats": "Unread", "refresh inbox": "Get New Mail", "jump to latest": "Scroll to bottom", "quick switcher": "Jump to…"}
PAIRS = ("mute|unmute", "pause|play", "turn off camera|turn on camera", "turn on shuffle|turn off shuffle", "mark as read|mark as unread",
         "rotate right|rotate left", "next|previous", "next episode|previous episode", "next email|previous email", "junk|mark as junk")


def _words(text):
    return " ".join(_phrase(text).words)


def _pressed(said, *names):
    table = ElementTable("t1", 1, 1440, 900, {n: {"role": "AXButton", "title": t, "x": 10, "y": 30 * n, "w": 80, "h": 20} for n, t in enumerate(names, 1)})
    got = find(said, table=table)
    return names[int(got.lines[0].split("#")[1]) - 1] if got else None


def _family(text):
    group = next((g for g in SAME_THING if _words(text) in map(_words, g)), None)
    return list(group) if group else [text, *ONE_WAY.get(_words(text), ())]


def test_every_group_presses_its_own_control_only():
    assert all(_pressed(said, name) == name for said, name in SEEN.items())
    spoken = [*SAME_THING, *((k, *v) for k, v in ONE_WAY.items())]
    assert all(k == _words(k) for k in ONE_WAY)  # a one-way key is already in the form the matcher looks up
    assert len({_words(p) for g in SAME_THING for p in g}) == len([p for g in SAME_THING for p in dict.fromkeys(map(_words, g))])  # no phrase in two groups
    for group in spoken:
        others = [g[0].title() for g in spoken if g is not group and not set(map(_words, g)) & set(map(_words, group))]
        assert [p for i, p in enumerate(group) if _pressed(p, group[i - 1], *others) not in (group[i - 1], None)] == []


def test_no_group_holds_a_guarded_name():
    old = {"send", "enviar", "envia", "envialo", "mandalo", "manda", "mandar", "delete", "borrar", "borra", "eliminar", "elimina"}
    spoken = [*SAME_THING, *((k, *v) for k, v in ONE_WAY.items())]
    assert {w for g in spoken for p in g for w in _words(p).split() if w in GUARDED} <= old
    fresh = [g for g in spoken if not old & {w for p in g for w in _words(p).split()}]
    assert len(fresh) > 50 and [p for g in fresh for p in g if judge_name(p)] == []
    assert [p for g in fresh for p in g if _pressed(p, *(w.title() for w in GUARDED))] == []


def test_toggle_pairs_never_cross():
    for pair in PAIRS:
        one, other = (_family(side) for side in pair.split("|"))
        assert len(one) > 1 < len(other)
        assert all(_pressed(said, other[0]) is None for said in one) and all(_pressed(said, one[0]) is None for said in other)
        assert _pressed(one[0], one[-1]) == one[-1] and _pressed(other[0], other[-1]) == other[-1]
    move = [{"path": ["Message", "Move to Junk"], "keys": "shift+cmd+j", "enabled": True}]  # opening the Junk folder never moves the email there
    assert [s for s in _family("junk") if find(s, table=ElementTable("t1", 1, 1440, 900, {}), menu=move)] == []


def test_sent_never_reaches_send():
    sent = _family("sent items")
    assert len(sent) > 3 and "enviados" in sent
    assert [s for s in sent if _pressed(s, "Send", "Enviar", "Sent") not in (None, "Sent")] == []
    assert _pressed("sent mail", "Send", "Sent") == "Sent" and _pressed("enviados", "Enviar", "Enviados") == "Enviados"
    assert [s for s in ("send", "enviar", "envia", "manda") if _pressed(s, "Sent", "Enviados", "Sent Mail")] == []
