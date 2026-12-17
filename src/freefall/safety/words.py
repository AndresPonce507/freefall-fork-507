"""The word lists of the offline guard. Names are matched as whole words after folding (see offline._words)."""
from __future__ import annotations

import re
import unicodedata
from itertools import pairwise

from ..textfold import seen

TERMINALS = ("terminal", "iterm", "ghostty", "warp", "scripteditor", "alacritty", "kitty", "wezterm", "hyper", "tabby")
SETTINGS_APPS = ("systemsettings", "systempreferences", "settings", "ajustesdelsistema")  # a press or click there asks, off the everyday panes
SENSITIVE_APPS = TERMINALS + SETTINGS_APPS + (
    "uninstall", "installer", "keychainaccess", "1password", "bitwarden", "lastpass", "dashlane", "keepass", "enpass", "nordpass", "protonpass", "passwords",
)
CODE = frozenset({"code", "visualstudiocode", "vscode", "codeinsiders", "cursor", "vscodium"})  # a terminal inside: the editor's tab is not it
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
    "join", "unirse", "unirme", "unete", "membership", "membresia", "sponsor", "execute", "ejecutar",
    "preorder", "reorder", "prebook", "ordenar", "ordena", "ordene", "acuerdo", "acepto", "acepta", "acepte", "transferencia", "deposito", "retiro", "donation", "donacion",
    "renew", "renovar", "resubscribe", "unlink", "desvincular", "wipe", "trust", "redeem", "claim", "exchange", "otorgar", "conceder", "daracceso", "giveaccess", "fullaccess",
    "makepublic", "hacerpublico", "hazpublico", "hazlopublico", "startsharing", "screensharing", "cashadvance", "convertcurrency", "exchangenow", "addcard", "addpeople", "addfunds",
    "addmoney", "topup", "joinpremium", "gopremium", "getpremium", "joinpro", "gopro", "becomemember", "becomepatron", "mejoraplan", "mejorarplan", "pruebagratis",
    "pruebagratuita", "comenzarprueba", "iniciarprueba", "hacerllamada", "hacertransferencia", "hacerdeposito", "hacerpago", "hacercompra", "hacerreserva",
    "hacerreservacion", "hacerdonacion", "hacerenvio", "hacerorden", "redial", "ordering", "buying", "paying", "purchasing", "subscribing", "donating", "deleting", "pagando", "comprando", "eliminando", "borrando", "reservando",
    "suscribite", "eliminate", "destroy", "purge", "shred", "aniquilar", "destruir", "basura", "gettickets", "getticket", "conseguirentradas", "debitar", "cobro", "tweet", "retweet", "repost", "envia", "envialo", "manda", "mandar", "elimina", "elimine", "borra", "borre", "suprimir", "quitar",
    "openanyway", "pledge", "golive", "venmo", "zelle", "remit", "remesa", "wirefunds", "present", "anyonewith", "cualquierpersona", "collaborator", "collaborators",
    "makeowner", "forwarding", "forwardacopy", "createfilter", "sshkey", "gpgkey", "deploykey", "generatetoken", "newtoken", "createtoken", "apppassword", "webhook",
})
REFUSED = frozenset({"allow", "send", "share", "install", "accept", "agree", "permitir", "enviar", "compartir", "instalar", "aceptar"})  # "Don't Allow": a No, not a Yes
SPANISH_REFUSED = frozenset({"permitir", "enviar", "compartir", "instalar", "aceptar"})
PANES = frozenset({"general", "about", "wifi", "bluetooth", "network", "displays", "sound", "notifications", "focus", "battery", "appearance", "wallpaper",
                   "desktopdock", "controlcenter", "keyboard", "trackpad", "mouse", "datetime", "languageregion"})  # System Settings panes that only tune the Mac
LINKS = frozenset({"wifi", "bluetooth", "airplane", "network"})  # a switch with one of these cuts Freefall's link to Claude or his headset, even on its own pane
# Whole words after folding: "Log Out Alex…" holds "logout". Quitting one app is not here; it is his to undo.
LOGOUTS = frozenset({"logout", "signout", "cerrarsesion", "cierrasesion", "cierresesion", "logoff", "disconnect", "desconectar",
                       "logmeout", "signmeout", "signoff"})  # these ask on a button too, not only in a menu
LOG_VERBS = frozenset({"cerrar", "cierra", "cierre", "terminar", "termina", "finalizar", "close", "closes", "end", "ends", "terminate", "salir", "salga", "exit", "leave"})
LOG_NOUNS = frozenset({"sesion", "sesiones", "session", "sessions", "cuenta", "account", "device", "devices", "dispositivo", "dispositivos"})
FILLERS = frozenset({"me", "my", "your", "the", "this", "that", "these", "those", "a", "an", "yourself", "myself", "device", "devices", "from", "of",
                     "la", "el", "los", "las", "lo", "un", "una", "tu", "mi", "su", "de", "del", "en", "al", "esta", "este", "dispositivo",
                     "other", "others", "computer", "computers", "browser", "browsers", "folder", "file", "document", "album", "page", "link", "it"})  # "Sign me out", "hacer un pedido"
ENDS = LOGOUTS | {"restart", "reiniciar", "shutdown", "apagar", "emptytrash", "emptybin", "vaciarpapelera"}
BINS = frozenset({"bin", "junk", "deleted", "trash", "papelera"})  # "Empty" in a label or the window title with one of these empties it for good
CANCELS = frozenset({"cancel", "cancelar"})  # risky only next to what it ends
CANCELLED = frozenset({"subscription", "plan", "order", "membership", "suscripcion", "account", "cuenta", "booking", "reservation", "reserva", "flight",
                       "vuelo", "ticket", "tickets", "trip", "pedido", "contract", "contrato", "service", "appointment", "cita", "policy", "poliza"})
# A verb and a thing anywhere in one name: "Cancel order", "Make admin", "Turn off 2FA", "Clear history" ("all" and "cache" stay out: "Clear All" is everyday).
PAIRS = (
    (CANCELS, CANCELLED),
    (frozenset({"make", "set", "add", "give", "change", "grant", "promote", "demote", "hacer", "dar", "cambiar"}),
     frozenset({"admin", "owner", "role", "permission", "visibility", "collaborator", "moderator", "administrador", "permisos", "rol"})),
    (frozenset({"disable", "turnoff", "desactivar", "deshabilitar", "desactiva"}), frozenset({"2fa", "mfa", "twofactor", "2step", "twostep", "sso", "filevault", "firewall", "passcode", "dospasos"})),
    (frozenset({"clear", "limpiar"}), frozenset({"history", "historial", "browsing", "browsingdata", "datos"})),
)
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
MAKES = frozenset({"create", "generate", "regenerate", "roll", "download", "crear", "generar"})  # making or fetching one: a button, not a field a password is typed in
SHOWN = frozenset({"password", "contrasena", "apikey", "token", "secret", "clave", "privatekey", "recoverykey", "seedphrase", "passkey",
                   "secretkey", "livekey", "key", "recoverycode", "backupcode", "codigosderecuperacion"})
# Words that are a step on every button, menu item and click, and a thing only in a link of six words or more that is a headline ("executive order").
AMBIG = frozenset({"order", "call", "agree", "replace", "erase", "pedir", "pedido", "post", "book", "trust", "redeem", "claim", "exchange", "ordenar", "ordena", "ordene", "acuerdo",
                   "join", "execute", "sponsor"})
IMPERATIVES = frozenset({"run", "compra", "paga", "pide", "comparte", "vende", "dona", "transfiere", "suscribete", "renueva", "autoriza", "permite", "confirma", "aprueba",
                         "firma", "instala", "invita", "publica", "mejora", "retira", "deposita", "reembolsa", "alquila"})  # a command at the start of a name ("Run Task"), a thing inside one ("Every Home Run"); elsewhere a news verb
LEAD_IN = frozenset({"and", "to", "then", "please", "or", "can", "will", "let", "us", "you", "we", "just", "so", "now"})  # a word after these is a command
# Everyday names that hold one, run only as the whole name.
EVERYDAY = frozenset({"order by", "order by date", "sort order", "find and replace", "call of duty", "order of the phoenix", "post malone", "posts", "calls", "orders", "on call", "end call",
                      "order history", "order details", "order status", "view order", "track order", "ver pedido", "seguir mi pedido", "historial de pedidos", "book club", "book review",
                      "book notes", "where to buy", "sell on amazon", "stop share", "stop sharing", "stop presenting"})
THINGS_OF = frozenset({"order", "call", "post", "book", "trust", "claim", "exchange"})  # "Order of operations": a thing, not a step; "Order by phone" is one
ASKS_YOU = frozenset({"click", "tap", "press", "here", "your", "you", "tu", "su", "aqui"})  # a name that talks to him is a command, not a title
TITLE_OK = frozenset({"yes", "si", "ok"})  # words a headline holds without being a step
# Steps when said to him ("Go ahead and restart"); a headline about somebody else may hold them ("Apple to restart production").
ACTS = frozenset({"continue", "continuar", "install", "instala", "instale", "reset", "rent", "alquila", "alquile", "shutdown", "shut", "restart", "reiniciar", "reinicia", "reinicie", "apagar", "apaga", "apague"})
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


def compact(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", norm(text))


def card(text: str) -> bool:
    """A card number (13 to 19 digits that pass the Luhn check) anywhere in the text."""
    luhn = lambda digits: sum(sum(divmod(int(c) * (1 + i % 2), 10)) for i, c in enumerate(reversed(digits))) % 10 == 0
    return any(luhn(re.sub(r"\D", "", m)) for m in re.findall(r"\d(?:[ -]?\d){12,18}", text))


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


def refusal(name: str, tokens: list[str]) -> bool:
    """Don't/Do not/Never plus one word, or "No" plus one Spanish word with only spaces between ("No, Send" is a send)."""
    if tokens[:2] in (["don", "t"], ["do", "not"]):
        rest = tokens[2:]
    elif tokens[:1] == ["never"] or tokens[:1] == ["no"] and re.fullmatch(r"\s*no\s+\S+\s*", norm(name)) and tokens[1:2] and tokens[1] in SPANISH_REFUSED:
        rest = tokens[1:]
    else:
        return False
    return len(rest) == 1 and rest[0] in REFUSED


def everyday(name: str, listed: bool = True) -> bool:
    tokens = re.findall(r"[a-z0-9]+", norm(name))
    if listed and refusal(name, tokens):
        return True
    of = tokens[:1] and tokens[0] in THINGS_OF and tokens[1:2] == ["of"] and not CURRENCY.search(name)
    return " ".join(tokens) in EVERYDAY or bool(of and not held(words_of([" ".join(tokens[2:])]), RISKY | HELD))


def acts(words: set[str]) -> bool:
    return any(held(words, verbs) and held(words, things) for verbs, things in PAIRS)


def bare_reveal(names: list[str], title: str) -> bool:
    """A name that is only Show or Reveal, on a page about keys, tokens or passwords."""
    tokens = {t for n in names for t in re.findall(r"[a-z0-9]+", norm(n))}
    return bool(tokens) and tokens <= REVEALS - {"view", "ver"} and held(words_of([title]), SHOWN)


def lookalike(names: list[str]) -> bool:
    return any(c.isalpha() and not c.isascii() for n in names for c in norm(n))


def held(words: set[str], kinds: frozenset[str] = HELD) -> bool:
    return bool((words | {w.removesuffix("s") for w in words}) & kinds)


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
