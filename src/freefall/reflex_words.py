"""Everyday words for one button or menu item: the tables reflex.py matches with."""

SAME_THING = (  # everyday words for one button or menu item
    ("refresh", "reload", "reload page", "refresh page", "recarga", "recarga pagina", "recargar", "recargar pagina", "actualizar",
     "actualizar pagina", "volver a cargar", "volver a cargar la pagina"),
    ("new email", "new mail", "new message", "compose", "compose email", "compose new email", "compose new mail", "compose new message",
     "write new email", "nuevo correo", "nuevo mensaje", "redactar", "redactar correo", "redactar nuevo correo"),
    ("check mail", "check email", "check for new mail", "check new mail", "get mail", "get new mail", "revisa correo", "revisar correo",
     "obtener correo nuevo", "obtener correo", "buscar correo nuevo"),
    ("full screen", "fullscreen", "enter full screen", "pantalla completa", "entrar en pantalla completa"),
    ("preferences", "settings", "preferencias", "ajustes", "configuracion"),
    ("undo", "deshacer", "deshaz"), ("redo", "rehacer", "rehaz"), ("copy", "copia", "copiar"), ("paste", "pega", "pegar"), ("cut", "corta", "cortar"),
    ("select all", "selecciona todo", "seleccionar todo"), ("reply", "responde", "responder"), ("send", "enviar", "envia", "envialo", "mandalo", "manda", "mandar"),
)
ONE_WAY = {  # "archive this email" is the Archive button, and never Delete
    "archive email": ("archive",), "archive mail": ("archive",), "delete email": ("delete",), "delete mail": ("delete",),
    "archivar correo": ("archivar",), "archiva correo": ("archivar",),
    "eliminar correo": ("eliminar",), "elimina correo": ("eliminar",), "borrar correo": ("borrar",), "borra correo": ("borrar",),
}
ORDINALS = frozenset({"first", "second", "third", "fourth", "fifth", "last", "next", "previous", "other", "another", "same", "primer", "primero", "otro", "otra"})
CLOSING = frozenset({"close", "quit", "exit", "cerrar", "cierra", "salir"})
