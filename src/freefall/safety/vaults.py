"""Password stores: no picture, no list and no step of Freefall while one is in front."""
from __future__ import annotations

from collections.abc import Sequence

from ..commands import MUTATING, Command
from .verdict import Verdict
from .words import SENSITIVE_APPS, TERMINALS, compact

SYSTEM_APPS = ("uninstall", "installer", "systemsettings", "systempreferences", "settings", "ajustesdelsistema", "preferenciasdelsistema")
# Names (letters and digits only, no accents) of apps that can show a password; the Mac gets the list. The system's own may, yet Claude must still use them.
PASSWORD_APPS = tuple(dict.fromkeys((*(a for a in SENSITIVE_APPS if a not in TERMINALS), "contrasenas", "ajustesdelsistema", "preferenciasdelsistema",
                                     "llavero", "authy", "authenticator")))
VAULT_APPS = tuple(a for a in PASSWORD_APPS if a not in SYSTEM_APPS)


def password_app(app: str | None, names: Sequence[str] = PASSWORD_APPS) -> bool:
    return bool(app) and any(n in compact(app) for n in names)


def vault_verdict(cmd: Command, app: str | None, after: Command | None = None) -> Verdict | None:
    """A step (or a click on a name not yet bound) while a password store is in front, or just after an open of one, is refused; opening another app is the way out."""
    near = (app, after.args["text"] if after is not None and after.verb == "open" else None)  # an open just before: not yet known to be in front
    return Verdict("deny", "a password app is in front") if cmd.verb in MUTATING - {"open"} | {"named", "select", "readback"} and any(password_app(a, VAULT_APPS) for a in near) else None
