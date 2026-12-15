"""The word lists of the offline guard. Names are matched as whole words after folding (see offline._words)."""
from __future__ import annotations

import re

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
    "compra", "compre", "paga", "pague", "contratar", "abonar", "facturar",
    "cashout", "wiremoney", "cardnumber", "copycard",
    "tweet", "retweet", "repost", "envia", "envialo", "manda", "mandar", "elimina", "elimine", "borra", "borre", "suprimir", "quitar",
})
# Whole words after folding: "Log Out Alex…" holds "logout". Quitting one app is not here; it is his to undo.
LOGOUTS = frozenset({"logout", "signout", "cerrarsesion", "cierrasesion", "cierresesion", "logoff", "disconnect", "desconectar"})  # these ask on a button too, not only in a menu
ENDS = LOGOUTS | {"restart", "reiniciar", "shutdown", "apagar", "emptytrash", "emptybin", "vaciarpapelera"}
CANCELS = frozenset({"cancel", "cancelar"})  # risky only next to what it ends
CANCELLED = frozenset({"subscription", "plan", "order", "membership", "suscripcion"})
CHAT = frozenset({"message", "reply", "comment", "chat", "mensaje", "responder", "comentario"})
# What goes ahead by itself after a countdown is only a send or a delete; everything else that asks waits for his Yes.
AUTO = frozenset({"send", "post", "publish", "share", "delete", "remove", "trash", "enviar", "publicar", "compartir", "borrar",
                  "eliminar", "papelera", "tweet", "retweet", "repost", "envia", "envialo", "manda", "mandar", "elimina", "elimine", "borra", "borre",
                  "suprimir", "quitar"})
FOREVER = frozenset({"forever", "permanently", "permanent", "permanentemente", "definitivamente", "siempre", "account", "cuenta",
                     "all", "everything", "todo", "todos"})  # deleting for good waits, like emptying the trash
SOFT = frozenset({"continue", "continuar", "book", "yes", "si", "ok", "trade", "swap", "stake", "invest", "rent", "install", "reset"})  # a headline holds these
CONTENT = frozenset({"watching", "reading", "review", "reviews", "news", "trailer", "video", "videos", "article", "episode",
                     "podcast", "club", "story", "chapter", "viendo", "leyendo", "resena", "noticias", "capitulo"})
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
})
HELD = ((RISKY - AUTO) | MONEY | ENDS | SECRET)  # a word of these anywhere near a step keeps it waiting for him
SEARCHY = frozenset({"search", "find", "buscar", "busqueda"})  # a form's address or URL field is not a search box
ASKS = frozenset({"ask", "assistant", "chatgpt", "gemini", "claude", "copilot"})  # "Search or ask ...": an AI chat box
# Brand names that hold a risky word inside a capital-letter compound: kept whole, not split into "Mac" + "Book".
# Only these exact spellings; any other camel-case name still splits ("SendMessage", "PlaceOrder").
BRANDS = re.compile(r"(?<![A-Za-z])(?:MacBook|PayPal|SendGrid|SendBird|PostHog|Postmates|OrderUp|DocuSign|HelloSign|WeTransfer|TweetDeck"
                    r"|OkCupid|SharePoint|ShareFile|BookMyShow|BookStack)(?![a-z])")
