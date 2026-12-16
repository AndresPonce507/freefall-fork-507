"""Which names `open "<name>"` can find on this Mac, so "open ESPN" goes to Claude at once instead of failing twice first.

The Mac app resolves the name (OpenTarget.pick); this is the same rule, never wider: a name it cannot find is not tried here.
"""
from __future__ import annotations

import os
import re
import sys

from .textfold import fold

APP_DIRS = ("/Applications", "/Applications/Utilities", "/System/Applications", "/System/Applications/Utilities", "/System/Library/CoreServices")
# The spoken folder names (OpenTarget.folders) and other everyday app names (OpenTarget.aliases), as the Mac app has them.
FOLDERS = frozenset({"home", "home folder", "desktop", "documents", "downloads", "pictures", "music", "movies", "public", "applications"})
FOLDERS_ES = {"escritorio": "Desktop", "documentos": "Documents", "descargas": "Downloads", "imagenes": "Pictures", "fotos": "Pictures",
              "musica": "Music", "peliculas": "Movies"}  # spoken in Spanish; the Mac is told the English name
ALIASES = {
    "vs code": "Visual Studio Code", "vscode": "Visual Studio Code", "code": "Visual Studio Code", "settings": "System Settings",
    "system preferences": "System Settings", "imessage": "Messages", "texts": "Messages", "itunes": "Music",
    "mensajes": "Messages", "correo": "Mail", "notas": "Notes", "calendario": "Calendar", "contactos": "Contacts", "mapas": "Maps",
    **{m: f"Microsoft {m}" for m in ("word", "excel", "powerpoint", "outlook", "teams", "onenote")},
}


def _apps_in(folder: str) -> list[str]:
    try:
        return os.listdir(folder)
    except OSError:
        return []


def installed() -> list[str] | None:
    """App names without ".app": the app folders, and one folder deep in /Applications and ~/Applications. None off a Mac: unknown."""
    if sys.platform != "darwin":
        return None
    found = []
    for folder in (*APP_DIRS, os.path.expanduser("~/Applications")):
        top = _apps_in(folder)
        found += top
        if folder.endswith("/Applications") and not folder.startswith("/System"):
            found += [a for sub in top if not sub.endswith(".app") for a in _apps_in(f"{folder}/{sub}")]
    return [a[:-4] for a in found if a.endswith(".app")]


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", fold(text).lower())


def opens(name: str) -> bool:
    """True when the Mac can find `name`: a web address, a path, a home folder, or an installed app (its own name, an everyday name, or the one app whose name holds every word)."""
    names = installed()
    if names is None or "/" in name or name.lower() in FOLDERS:
        return True
    spoken = [w for w in _words(name) if w not in ("the", "app", "desktop")] or _words(name)
    if any(n.lower() == name.lower() for n in names) or ALIASES.get(" ".join(spoken)) in names:
        return True
    return len("".join(spoken)) > 2 and sum(set(spoken) <= set(_words(n)) for n in set(names)) == 1
