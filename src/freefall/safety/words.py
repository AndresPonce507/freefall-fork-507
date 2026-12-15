"""The word lists of the offline guard. Names are matched as whole words after folding (see offline._words)."""
from __future__ import annotations

import re
import unicodedata
from itertools import pairwise

RISKY = frozenset({
    "send", "post", "publish", "pay", "buy", "purchase", "order", "checkout", "transfer", "withdraw", "deposit",
    "confirm", "approve", "accept", "agree", "sign", "submit", "delete", "remove", "erase", "trash", "discard",
    "reset", "revoke", "install", "uninstall", "allow", "grant", "share", "invite", "merge", "deploy", "ok",
    "yes", "continue", "proceed", "enviar", "publicar", "pagar", "comprar", "transferir", "confirmar",
    "aprobar", "aceptar", "firmar", "borrar", "eliminar", "instalar", "permitir", "compartir", "invitar",
    "continuar", "si", "refund", "charge", "payment", "payout", "paid", "authorize", "void", "unsubscribe",
    "replace", "overwrite", "dontsave", "redirect", "call", "clearchat", "paperplane", "squareandarrowup",
    "xmarkbin", "reembolsar", "reembolso", "cobrar", "pago", "autorizar", "anular", "reemplazar", "vaciar",
    "papelera", "noguardar", "descartar", "retirar", "depositar", "restablecer", "revocar", "desinstalar",
    "llamar", "book", "booking", "reserve", "reservation", "reservar", "reserva",
    "subscribe", "suscribir", "suscribirse", "suscribirme", "donate", "donar", "upgrade", "freetrial", "rent", "alquilar",
    "sell", "vender", "trade", "swap", "stake", "invest", "invertir", "bid", "pujar", "withdrawal", "unsend", "finalizarcompra",
    "realizarpedido", "tramitarpedido", "hacerpedido", "deactivate", "desactivar", "closeaccount", "cerrarcuenta", "emptyspam",
    "vaciarspam", "showpassword", "copypassword", "revealpassword", "mostrarcontrasena", "vercontrasena",
    "pedir", "reservacion", "reservaciones", "compra", "compre", "paga", "pague", "contratar", "abonar", "facturar",
    "cashout", "wiremoney", "cardnumber", "copycard",
    "tweet", "retweet", "repost", "envia", "envialo", "manda", "mandar", "elimina", "elimine", "borra", "borre", "suprimir", "quitar",
})
# Whole words after folding: "Log Out Alex…" holds "logout". Quitting one app is not here; it is his to undo.
LOGOUTS = frozenset({"logout", "signout", "cerrarsesion", "cierrasesion", "cierresesion", "logoff", "disconnect", "desconectar",
                       "logmeout", "signmeout"})  # these ask on a button too, not only in a menu
LOG_VERBS = frozenset({"cerrar", "cierra", "cierre", "terminar", "termina", "finalizar", "close", "end"})  # "Cerrar la sesión": not next to each other
ENDS = LOGOUTS | {"restart", "reiniciar", "shutdown", "apagar", "emptytrash", "emptybin", "vaciarpapelera"}
BINS = frozenset({"bin", "junk", "deleted"})  # "Empty" next to one of these empties it for good ("trash" and "papelera" are risky alone)
CANCELS = frozenset({"cancel", "cancelar"})  # risky only next to what it ends
CANCELLED = frozenset({"subscription", "plan", "order", "membership", "suscripcion"})
CHAT = frozenset({"message", "reply", "comment", "chat", "mensaje", "responder", "comentario"})
# What goes ahead by itself after a countdown is only a send or a delete; everything else that asks waits for his Yes.
AUTO = frozenset({"send", "post", "publish", "share", "delete", "remove", "trash", "enviar", "publicar", "compartir", "borrar",
                  "eliminar", "papelera", "tweet", "retweet", "repost", "envia", "envialo", "manda", "mandar", "elimina", "elimine", "borra", "borre",
                  "suprimir", "quitar"})
PLAIN = AUTO | frozenset({  # the only other words a name that counts down may hold: fillers and everyday things sent or deleted
    "a", "an", "the", "to", "it", "this", "now", "move", "button", "btn", "message", "messages", "email", "emails", "mail",
    "reply", "comment", "post", "photo", "photos", "file", "files", "draft", "conversation", "chat", "note", "notes", "feedback",
    "el", "la", "lo", "los", "las", "un", "una", "al", "esto", "ahora", "mover", "mensaje", "mensajes", "correo", "correos",
    "respuesta", "comentario", "publicacion", "foto", "fotos", "archivo", "archivos", "borrador", "conversacion", "nota", "notas",
})
FOREVER = frozenset({"forever", "permanently", "permanent", "permanentemente", "definitivamente", "siempre", "account", "cuenta",
                     "all", "everything", "todo", "todos"})  # deleting for good waits, like emptying the trash
PUSH = frozenset({"now", "ahora"})  # "Book now - 320 reviews": a button with a count, not a headline
SOFT = frozenset({"continue", "continuar", "book", "yes", "si", "ok", "trade", "swap", "stake", "invest", "rent", "install", "reset"})  # a headline holds these
CONTENT = frozenset({"watching", "reading", "review", "reviews", "news", "trailer", "video", "videos", "article", "episode",
                     "podcast", "club", "story", "chapter", "viendo", "leyendo", "resena", "noticias", "capitulo"})
CURRENCY = re.compile(r"[$\u20ac\u00a3\u00a5]")
MONEY = frozenset({
    "subscribe", "subscription", "donate", "donation", "donar", "donacion", "cart", "carrito", "invoice", "factura", "money",
    "dinero", "funds", "bank", "banco", "cash", "credit", "debit", "wire", "tip", "bitcoin", "crypto", "paypal", "venmo",
    "stripe", "suscribir", "suscribirse", "suscripcion", "compra", "pedido", "price", "precio", "total",
})
SECRET = frozenset({
    "password", "passcode", "passwd", "card", "cvv", "cvc", "pin", "iban", "routing", "accountnumber",
    "contrasena", "clave", "tarjeta", "pwd", "secret", "token", "passphrase", "passkey", "ssn", "apikey", "securitycode",
    "codigodeseguridad", "seedphrase", "privatekey", "recoverykey", "verificationcode", "onetimecode", "otp",
    "codigodeverificacion", "numerodecuenta", "socialsecuritynumber",
    "2fa", "mfa", "credentials", "credenciales", "authenticationcode",
})
HELD = ((RISKY - AUTO) | MONEY | ENDS | SECRET)  # a word of these anywhere near a step keeps it waiting for him
# The words of a page's title that stop a countdown: money, checkout, payment, booking, log-out and trash; not "order", "call" or "sign".
PAGE = (MONEY | LOGOUTS | BINS) - {"tip", "total", "price", "precio"} | frozenset({
    "emptytrash", "emptybin", "vaciarpapelera", "trash", "papelera", "checkout", "pay", "pagar", "buy", "comprar", "purchase", "payment",
    "payout", "pago", "transfer", "withdraw", "deposit", "refund", "charge", "paid", "booking", "reserve", "reservation", "reserva", "reservar"})
# Showing, copying or exporting a key, token or password.
REVEALS = frozenset({"show", "reveal", "copy", "export", "view", "unhide", "mostrar", "ver", "revelar", "copiar", "exportar"})
SHOWN = frozenset({"password", "contrasena", "apikey", "token", "secret", "clave", "privatekey", "recoverykey", "seedphrase", "passkey",
                   "secretkey", "livekey"})
# A step in a short name or at its start or after one of STEP_AFTER ("Place order", "Call Mom"), a thing in a sentence ("executive order").
AMBIG = frozenset({"order", "call", "agree", "replace", "erase", "pedir", "post"})
SURE = frozenset({"erase"})  # a step wherever it stands as a word: "era se" only reads like it
STEP_AFTER = frozenset({"place", "complete", "finish", "finalize", "make", "review", "to", "please", "click", "tap", "press", "then", "just"})
STEP_NEXT = frozenset({"it", "them", "this", "that", "these", "those", "the", "a", "an", "your", "my", "all", "everything", "now", "again", "today"})  # "post it"
THING_NEXT = frozenset({"by", "of", "up", "is", "was", "has", "are"})  # "Order by date", "Call of Duty", "Order is on its way"
ASKS_YOU = frozenset({"click", "tap", "press", "here", "your", "you", "my", "this", "these", "today", "tu", "su", "mi", "hoy", "aqui"})  # a name that talks to him is a step
TITLE_OK = (SOFT - {"trade", "swap", "stake", "invest"}) | {"shutdown", "restart", "reiniciar", "apagar"}  # words a headline holds without being a step
SEARCHY = frozenset({"search", "find", "buscar", "busqueda"})  # a form's address or URL field is not a search box
ASKS = frozenset({"ask", "assistant", "chatgpt", "gemini", "claude", "copilot"})  # "Search or ask ...": an AI chat box
# Brand names that hold a risky word inside a capital-letter compound: kept whole, not split into "Mac" + "Book".
# Only these exact spellings; any other camel-case name still splits ("SendMessage", "PlaceOrder").
BRANDS = re.compile(r"(?<![A-Za-z])(?:MacBook|PayPal|SendGrid|SendBird|PostHog|Postmates|OrderUp|DocuSign|HelloSign|WeTransfer|TweetDeck"
                    r"|OkCupid|SharePoint|ShareFile|BookMyShow|BookStack|BookBub|TransferWise)(?![a-z])")


GLUE_NOUNS = frozenset({"now", "place", "complete", "message", "account", "order", "out", "money", "payment", "access", "email", "ahora", "mensaje", "cuenta",
                        "sesion", "pedido", "pago", "all", "item", "compra"})
GLUE = frozenset(w for w in RISKY | LOGOUTS | GLUE_NOUNS if len(w) > 2)  # what a name written in one lowercase run may be made of
SITE = re.compile(r"(?<![\w.])([a-z0-9-]+)\.(com|net|org|io|co|app|ai|dev)\b")  # Booking.com is a site, not "booking"


def _glued(token: str) -> set[str]:
    """The words of GLUE that `token` is made of ("booknow" is book + now), else none; "bookmark" and "payload" stay whole."""
    cuts: dict[int, list[str]] = {0: []}
    for end in range(3, len(token) + 1):
        start = next((j for j in range(max(0, end - 12), end - 2) if j in cuts and token[j:end] in GLUE), None)
        if start is not None:
            cuts[end] = [*cuts[start], token[start:end]]
    pieces = cuts.get(len(token), [])
    return set(pieces) if len(pieces) > 1 and set(pieces) & RISKY else set()


def norm(text: str) -> str:
    text = BRANDS.sub(lambda m: m[0].lower(), text)  # MacBook is one word, not "book"
    text = unicodedata.normalize("NFKD", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text))  # sendButton -> send Button
    return "".join(c for c in text if unicodedata.category(c) not in ("Mn", "Cf")).casefold()


def _step(tokens: list[str], i: int, long: bool) -> bool:
    before = tokens[max(0, i - 2): i]
    if STEP_AFTER & set(before) or before[-1:] == ["and"] and "find" not in before:  # but "Find and Replace" is a dialog
        return True
    after = tokens[i + 1] if i + 1 < len(tokens) else ""
    opens = tokens[:i] in ([], ["i"]) and after not in THING_NEXT and not (long and after.endswith("ed"))  # "Call Mom", "I agree"; not "Order restored"
    return opens or after in STEP_NEXT


def nouns_in(name: str) -> set[str]:
    """The AMBIG words that read as a thing, not a step, in this name: "Your order has shipped", "Order of the Phoenix"."""
    tokens = re.findall(r"[a-z0-9]+", norm(name))
    long = sum(len(t) > 1 for t in tokens) > 4
    steps = {w for i, w in enumerate(tokens) if w in AMBIG and (w in SURE or _step(tokens, i, long))}
    return (AMBIG if long else AMBIG & set(tokens)) - steps  # in a long name "era se" is not "erase"


def held(words: set[str], kinds: frozenset[str] = HELD) -> bool:
    return bool((words | {w.removesuffix("s") for w in words}) & kinds)


def _plain(name: str) -> bool:
    """No risky word but one a title often holds; no send, delete, forever, "book now" or sum of money."""
    risk = words_of([name]) - nouns_in(name)
    push = risk & PUSH and risk & TITLE_OK  # "Book now - 320 reviews"; "Now That's What I Call Music" is a name
    return not held(risk - TITLE_OK) and not push and not risk & (AUTO | CANCELS | FOREVER) and not CURRENCY.search(name)


def is_headline(name: str) -> bool:
    """Five words or more that do not open on a risky one: a title, not a step."""
    tokens = [t for t in re.findall(r"[a-z0-9]+", norm(name)) if len(t) > 1]
    risk = words_of([name]) - nouns_in(name)
    return len(tokens) >= 5 and not held({tokens[0]} & risk) and not (risk & ASKS_YOU and risk & (SOFT | LOG_VERBS)) and _plain(name)


def is_content(name: str) -> bool:
    """A headline or video title: a content word or a long sentence, and no risky word but one a title often holds."""
    return bool(words_of([name]) & CONTENT) and _plain(name) or is_headline(name)


def words_of(texts: list[str]) -> set[str]:
    out: set[str] = set()
    for text in texts:
        tokens = re.findall(r"[a-z0-9]+", SITE.sub(r"\1\2", norm(text)))
        # Pairs and threes catch "Check out" and "Social security number"; the joined name catches "S e n d"; _glued, "booknow".
        out |= set(tokens) | {a + b for a, b in pairwise(tokens)} | {a + b + c for a, b, c in zip(tokens, tokens[1:], tokens[2:])}
        out |= {"".join(tokens)} | {p for t in tokens if len(t) > 5 for p in _glued(t)}
    return out
