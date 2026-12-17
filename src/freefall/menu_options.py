"""A menu item of the front app as an option the matcher can press: by its shortcut, or by its path in the menu bar."""

from __future__ import annotations

# reflex imports this module: its names are read when called, never at import
from . import reflex
from .act.keys import parse_combo
from .commands import quote
from .safety.offline import judge_name

MENU_ROLE = "AXMenuItem"
PAGE_MENUS = frozenset({"history", "historial", "bookmarks", "marcadores", "open recent", "abrir recientes"})  # lists of pages, not commands


def _menu_option(item: dict) -> reflex._Option:
    path, keys = item.get("path"), item.get("keys")
    name = str(path[-1]) if isinstance(path, list) and path else ""
    combo = parse_combo(keys) if isinstance(keys, str) else None
    lines = (f"press {'+'.join(combo)}",) if combo and not judge_name(name) else _menu_path_line(path) if not keys else None
    return reflex._Option(
        kind="menu",
        role=MENU_ROLE,
        name=name,
        named=(named := reflex._phrase(name)),
        key=reflex._key(named),
        enabled=item.get("enabled") is True,
        lines=lines,
        early=False,
    )


def _menu_path_line(path: object) -> tuple[str, ...] | None:
    """`menu "File > Export as PDF…"` for an item with no shortcut; the guard still judges every title on the path."""
    if not (isinstance(path, list) and len(path) > 1 and all(isinstance(t, str) and t.isprintable() and ">" not in t for t in path)):
        return None
    if reflex._norm(path[0]) in PAGE_MENUS or any(judge_name(t) for t in path):
        return None
    return (f"menu {quote(' > '.join(path))}",)
