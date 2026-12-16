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
    "system preferences": "System Settings", "imessage": "Messages", "texts": "Messages", "itunes": "Music", "apple music": "Music",
    "mensajes": "Messages", "correo": "Mail", "notas": "Notes", "calendario": "Calendar", "contactos": "Contacts", "mapas": "Maps",
    **{m: f"Microsoft {m}" for m in ("word", "excel", "powerpoint", "outlook", "teams", "onenote")},
}
PROTECTED = frozenset({"desktop", "documents", "downloads", "library"})  # lower case, as home disks ignore case; listing these can raise a macOS permission box: never read here
HEARD_AS = {"cloud": "claude"}  # the ear writes Claude as "cloud"
NUMBERS = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9"}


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


def _spoken(name: str) -> list[str]:
    return [w for w in _words(name) if w not in ("the", "app", "desktop")] or _words(name)


def _runs_to(said: str, named: str) -> bool:
    """The same letters run together, give or take a plural s."""
    return said in (named, named + "s", named.removesuffix("s"))


def resolve(name: str, loose: bool = False, names: list[str] | None = None) -> str | None:
    """The one installed app `name` means: its own name, an everyday name, or the one app whose name holds every word.

    `loose` also takes the one app whose letters, run together, are what he said: "whats app", "chat gpt", "one password", "message", "cloud" for Claude.
    """
    names = (installed() if names is None else names) or []
    spoken = _spoken(name)
    if exact := next((n for n in names if n.lower() == name.lower()), None):
        return exact
    if (alias := ALIASES.get(" ".join(spoken))) in names:
        return alias
    squeezed = len("".join(spoken)) > 2
    holding = [n for n in set(names) if set(spoken) <= set(_words(n))]
    if squeezed and len(holding) == 1:
        return holding[0]
    heard = {k for ws in (spoken, [*spoken, "app"]) for k in ("".join(ws), "".join(HEARD_AS.get(w, NUMBERS.get(w, w)) for w in ws))}
    runs = {n.lower(): n for n in names if any(_runs_to(k, "".join(_words(n))) for k in heard)}
    return next(iter(runs.values())) if loose and squeezed and len(runs) == 1 else None


def opens(name: str) -> bool:
    """True when the Mac can find `name`: a web address, a path, a home folder, or an installed app (its own name, an everyday name, or the one app whose name holds every word)."""
    names = installed()
    return names is None or "/" in name or name.lower() in FOLDERS or resolve(name, names=names) is not None


def _inside_home(path: str) -> bool:
    """A link that leads into a protected folder, or out of home, is not read."""
    home = os.path.realpath(os.path.expanduser("~"))
    rel = os.path.relpath(os.path.realpath(path), home).split(os.sep)
    return rel[0] != ".." and rel[0].lower() not in PROTECTED


def folder(name: str) -> str | None:
    """The one folder `name` means, never an app: a spoken folder name, or one in home, else the only one a level below; None: Claude's."""
    if (low := name.lower()) in FOLDERS:
        return "~/Music" if low == "music" else name  # "music" alone opens the Music app
    home = os.path.expanduser("~")
    tops = [d for d in _apps_in(home) if not d.startswith(".") and os.path.isdir(f"{home}/{d}") and _inside_home(f"{home}/{d}")]
    near = [d for d in tops if d.lower() == low]
    deep = [f"{d}/{e}" for d in tops for e in _apps_in(f"{home}/{d}") if e.lower() == low and not e.startswith(".") and os.path.isdir(f"{home}/{d}/{e}")]
    return "~/" + (near or deep)[0] if len(near) == 1 or (not near and len(deep) == 1) else None
