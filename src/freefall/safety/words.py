"""The word lists of the offline guard. Names are matched as whole words after folding (see offline._words)."""
from __future__ import annotations

import re
import unicodedata
from itertools import pairwise

from ..textfold import seen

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
    "realizarpedido", "tramitarpedido", "hacerpedido", "deactivate", "desactivar", "closeaccount", "cerrarcuenta", "cierracuenta", "cierrecuenta", "emptyspam",
    "vaciarspam", "showpassword", "copypassword", "revealpassword", "mostrarcontrasena", "vercontrasena",
    "pedir", "pedido", "reservacion", "reservaciones", "compra", "compre", "paga", "pague", "contratar", "abonar", "facturar",
    "cashout", "wiremoney", "cardnumber", "copycard",
    "preorder", "reorder", "prebook", "ordenar", "ordena", "ordene", "acuerdo", "acepto", "acepta", "acepte", "transferencia", "deposito", "retiro", "donation", "donacion",
    "renew", "renovar", "resubscribe", "unlink", "desvincular", "wipe", "trust", "redeem", "claim", "exchange", "otorgar", "conceder", "daracceso", "giveaccess", "fullaccess",
    "makepublic", "hacerpublico", "hazpublico", "hazlopublico", "startsharing", "screensharing", "cashadvance", "convertcurrency", "exchangenow", "addcard", "addpeople", "addfunds",
    "addmoney", "topup", "joinpremium", "gopremium", "getpremium", "joinpro", "gopro", "becomemember", "becomepatron", "mejoraplan", "mejorarplan", "pruebagratis",
    "pruebagratuita", "comenzarprueba", "iniciarprueba", "hacerllamada", "hacertransferencia", "hacerdeposito", "hacerpago", "hacercompra", "hacerreserva",
    "hacerreservacion", "hacerdonacion", "hacerenvio", "hacerorden", "redial", "ordering", "buying", "paying", "purchasing", "subscribing", "donating", "deleting", "pagando", "comprando", "eliminando", "borrando", "reservando",
    "suscribite", "eliminate", "destroy", "purge", "shred", "aniquilar", "destruir", "basura", "gettickets", "getticket", "conseguirentradas", "debitar", "cobro", "tweet", "retweet", "repost", "envia", "envialo", "manda", "mandar", "elimina", "elimine", "borra", "borre", "suprimir", "quitar",
})
# Whole words after folding: "Log Out Alex…" holds "logout". Quitting one app is not here; it is his to undo.
LOGOUTS = frozenset({"logout", "signout", "cerrarsesion", "cierrasesion", "cierresesion", "logoff", "disconnect", "desconectar",
                       "logmeout", "signmeout", "signoff"})  # these ask on a button too, not only in a menu
LOG_VERBS = frozenset({"cerrar", "cierra", "cierre", "terminar", "termina", "finalizar", "close", "closes", "end", "ends", "terminate", "salir", "salga", "exit", "leave"})
LOG_NOUNS = frozenset({"sesion", "sesiones", "session", "sessions", "cuenta", "account", "device", "devices", "dispositivo", "dispositivos"})
FILLERS = frozenset({"me", "my", "your", "the", "this", "that", "these", "those", "a", "an", "yourself", "myself", "device", "devices", "from", "of",
                     "la", "el", "los", "las", "lo", "un", "una", "tu", "mi", "su", "de", "del", "en", "al", "esta", "este", "dispositivo",
                     "other", "others", "computer", "computers", "browser", "browsers", "folder", "file", "document", "album", "page", "link", "it"})  # "Sign me out", "hacer un pedido"
ENDS = LOGOUTS | {"restart", "reiniciar", "shutdown", "apagar", "emptytrash", "emptybin", "vaciarpapelera"}
BINS = frozenset({"bin", "junk", "deleted"})  # "Empty" next to one of these empties it for good ("trash" and "papelera" are risky alone)
CANCELS = frozenset({"cancel", "cancelar"})  # risky only next to what it ends
CANCELLED = frozenset({"subscription", "plan", "order", "membership", "suscripcion", "account", "cuenta", "booking", "reservation", "reserva", "flight",
                       "vuelo", "ticket", "tickets", "trip", "pedido", "contract", "contrato", "service", "appointment", "cita", "policy", "poliza"})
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
SOFT = frozenset({"continue", "continuar", "yes", "si", "ok", "trade", "swap", "stake", "invest", "rent", "install", "reset"})  # a headline holds these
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
    "payout", "pago", "transfer", "withdraw", "deposit", "refund", "charge", "paid", "booking", "reserve", "reservation", "reserva", "reservar", "delete", "eliminar", "borrar", "wallet", "cartera", "billetera",
    "ticket", "tickets", "hotel", "hotels", "hoteles", "flight", "flights", "vuelo", "vuelos"})
CONFIRM = frozenset({"confirm", "approve", "place", "sign", "agree", "authorize", "review", "submit", "complete", "finalize", "confirma", "confirmar",
                     "aprobar", "firmar", "aceptar", "autorizar", "revisar", "realizar", "finalizar", "completar"})
DEALS = frozenset({"order", "payment", "transaction", "contract", "booking", "purchase", "pedido", "pago", "transaccion", "contrato", "reserva", "compra",
                   "reservation", "agreement", "transfer", "trade"})  # a title with one of each: a page that ends in a Yes
# Showing, copying or exporting a key, token or password.
REVEALS = frozenset({"show", "reveal", "copy", "export", "view", "unhide", "mostrar", "ver", "revelar", "copiar", "exportar"})
SHOWN = frozenset({"password", "contrasena", "apikey", "token", "secret", "clave", "privatekey", "recoverykey", "seedphrase", "passkey",
                   "secretkey", "livekey"})
# Words that are a step on every button, menu item and click, and a thing only in a link of six words or more that is a headline ("executive order").
AMBIG = frozenset({"order", "call", "agree", "replace", "erase", "pedir", "pedido", "post", "book", "trust", "redeem", "claim", "exchange", "ordenar", "ordena", "ordene", "acuerdo"})
IMPERATIVES = frozenset({"compra", "paga", "pide", "comparte", "vende", "dona", "transfiere", "suscribete", "renueva", "autoriza", "permite", "confirma", "aprueba",
                         "firma", "instala", "invita", "publica", "mejora", "retira", "deposita", "reembolsa", "alquila"})  # a Spanish command at the start of a name; elsewhere a news verb
LEAD_IN = frozenset({"and", "to", "then", "please", "or", "can", "will", "let", "us", "you", "we", "just", "so", "now"})  # a word after these is a command
# Everyday names that hold one, run only as the whole name.
EVERYDAY = frozenset({"order by", "order by date", "sort order", "find and replace", "call of duty", "order of the phoenix", "post malone", "posts", "calls", "orders", "on call", "end call"})
ASKS_YOU = frozenset({"click", "tap", "press", "here", "your", "you", "tu", "su", "aqui"})  # a name that talks to him is a command, not a title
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
AMOUNT = re.compile(r"[\d$\u20ac\u00a3\u00a5]|\b[a-z]\W+[a-z]\b", re.IGNORECASE)  # a figure, a currency sign, or "p a y"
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
    text = BRANDS.sub(lambda m: m[0].lower(), seen(text))  # MacBook is one word, not "book"
    text = unicodedata.normalize("NFKD", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text))  # sendButton -> send Button
    return "".join(c for c in text if unicodedata.category(c) not in ("Mn", "Cf")).casefold()


def first_word(text: str) -> str:
    return next(iter(re.findall(r"[a-z0-9]+", norm(text))), "")


def short(text: str) -> bool:
    return sum(len(t) > 1 for t in re.findall(r"[a-z0-9]+", norm(text))) <= 3


def auto(names: list[str]) -> bool:
    """Only a short plain send or delete of an everyday thing counts down; any other word in the name, a figure or a long name waits."""
    tokens = {t for n in names for t in re.findall(r"[a-z0-9]+", norm(n))}
    return bool(tokens & AUTO) and tokens <= PLAIN and all(short(n) for n in names) and not any(AMOUNT.search(n) for n in names)


def session_out(names: list[str]) -> bool:
    """A log-out in any words: a verb and a session, account or device anywhere in the name, or "log ... out"."""
    tokens = re.findall(r"[a-z0-9]+", norm(" ".join(names)))
    words = set(tokens)
    return bool(words & LOG_VERBS and words & LOG_NOUNS) or any(t in ("log", "sign") and {"out", "off"} & set(tokens[i + 1: i + 7]) for i, t in enumerate(tokens))


def everyday(name: str) -> bool:
    return " ".join(re.findall(r"[a-z0-9]+", norm(name))) in EVERYDAY


def page_holds(title: str) -> bool:
    """Money, booking, log-out or trash in a page's title, or a page that ends in a Yes: a click there waits for him."""
    return held(words_of([title]), PAGE) or confirm_page(title) or session_out([title])


def confirm_page(title: str) -> bool:
    """"Confirm your order", "Approve transaction": a page where one more Yes pays or signs."""
    words = words_of([title])
    return bool(words & CONFIRM and words & DEALS)


def held(words: set[str], kinds: frozenset[str] = HELD) -> bool:
    return bool((words | {w.removesuffix("s") for w in words}) & kinds)


def _plain(name: str, things: frozenset[str] = frozenset()) -> bool:
    """No risky word but one a title often holds (and `things`); no send, delete, forever, "book now" or sum of money."""
    if any(re.search("[a-z]", w) and not w.isascii() for w in re.findall(r"[^\W\d_]+", norm(name))):
        return False  # Latin and other letters in one word: "S\u0435nd" only looks like a title
    risk = words_of([name]) - things
    push = risk & PUSH and risk & TITLE_OK  # "Book now - 320 reviews"; "Now That's What I Call Music" is a name
    return not (risk - TITLE_OK) & HELD and not push and not risk & (AUTO | CANCELS | FOREVER) and not CURRENCY.search(name)


def is_headline(name: str, things: frozenset[str] = AMBIG) -> bool:
    """Six words or more, not opening on a risky one, no price, nothing said to him: a title, where an order or a call is a thing."""
    every = re.findall(r"[a-z0-9]+", norm(name))
    tokens = [t for t in every if len(t) > 1]
    starts = set(re.findall(r"[?!:.,;&\u2013\u2014-]\s*([a-z0-9]+)", norm(name))) | set(every[:1])  # "Your order has shipped" is a sentence; "Place your order" is not
    asked = {w for i, w in enumerate(every) if (i < 2 or every[i - 1] in LEAD_IN) and every[i + 1: i + 2] not in (["of"], ["by"])} | starts  # "Quick order", "and order", "? Book"
    things = things - asked
    says = ASKS_YOU & (set(tokens) - starts)
    return len(tokens) >= 6 and not held({tokens[0]} & (words_of([name]) - things), HELD | IMPERATIVES) and not says and _plain(name, things) and not session_out([name])


def is_content(name: str, things: frozenset[str] = frozenset()) -> bool:
    """A headline or video title: a content word or a long sentence, and no risky word but one a title often holds
    (`things` only where the click lands on a listed link: at a bare point every word is a step)."""
    return bool(words_of([name]) & CONTENT) and _plain(name) or is_headline(name, things)


def _site(m: re.Match[str]) -> str:
    """"Booking.com" and "Checkout.com" are one name; "Pay.com" on a button still says pay."""
    return m[0] if m[1] in RISKY - {"booking", "checkout"} else m[1] + m[2]


def words_of(texts: list[str]) -> set[str]:
    out: set[str] = set()
    for text in texts:
        tokens = re.findall(r"[a-z0-9]+", SITE.sub(_site, norm(text)))
        # Pairs and threes catch "Check out" and "Social security number"; the joined name catches "S e n d"; _glued, "booknow".
        out |= set(tokens) | {a + b for a, b in pairwise(tokens) if (a, b) != ("era", "se")} | {a + b + c for a, b, c in zip(tokens, tokens[1:], tokens[2:])}
        out |= {"".join(tokens)} | {p for t in tokens if len(t) > 5 for p in _glued(t)}
        out |= {a + tokens[i + k] for i, a in enumerate(tokens) for k in (2, 3, 4) if i + k < len(tokens) and set(tokens[i + 1: i + k]) <= FILLERS}  # "sign me out"
    return out
