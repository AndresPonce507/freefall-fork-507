"""Facts about the apps he uses, for the planner's prompt.

Every line is confirmed by the maker's own help page.
To add an app: add one Hint. A browser entry gives its own lines when the page is not
a known site; a site entry (`sites`) matches the end of a browser's page title.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Hint:
    apps: tuple[str, ...] = ()  # native app names, casefolded
    bundles: tuple[str, ...] = ()  # bundle ids; a known bundle decides over the name
    sites: tuple[str, ...] = ()  # page title endings in a browser, casefolded
    browser: bool = False
    lines: tuple[str, ...] = ()


HINTS: tuple[Hint, ...] = (
    Hint(
        apps=("mail",),
        bundles=("com.apple.mail",),
        lines=("cmd+n starts a new email", "press the Send button to send the email"),
    ),
    Hint(
        apps=("calendar",),
        bundles=("com.apple.iCal",),
        lines=("cmd+n adds a new event",),
    ),
    Hint(
        apps=("notes",),
        bundles=("com.apple.Notes",),
        lines=(
            "cmd+n starts a new note",
            "cmd+option+f searches all notes",
            "return in the notes list starts typing in the selected note",
        ),
    ),
    Hint(
        apps=("reminders",),
        bundles=("com.apple.reminders",),
        lines=("cmd+n starts a new reminder", "cmd+shift+n starts a new list"),
    ),
    Hint(
        apps=("finder",),
        bundles=("com.apple.finder",),
        lines=("cmd+shift+n makes a new folder",),
    ),
    Hint(
        apps=("slack",),
        lines=(
            "cmd+k jumps to a conversation",
            "cmd+f searches the current conversation",
            "shift+return starts a new line",
        ),
    ),
    Hint(
        apps=("safari",),
        bundles=("com.apple.Safari",),
        browser=True,
        lines=("to go to a website write open \"https://...\"; do not type it into the address bar", "cmd+f finds text on the page"),
    ),
    Hint(
        apps=("google chrome", "chrome"),
        bundles=("com.google.Chrome",),
        browser=True,
        lines=(
            "to go to a website write open \"https://...\"; do not type it into the address bar",
            "cmd+f opens the find bar for this page",
            "cmd+shift+a searches every open tab in every window",
        ),
    ),
    Hint(
        apps=("firefox", "arc", "brave browser", "microsoft edge"),
        browser=True,
        lines=("to go to a website write open \"https://...\"; do not type it into the address bar", "cmd+f finds text on the page"),
    ),
    Hint(
        sites=("gmail",),
        lines=("press the Send button to send the email",),
    ),
    Hint(
        sites=("whatsapp",),
        lines=("cmd+ctrl+n starts a new chat",),
    ),
)

_SEPARATOR = re.compile(r"\s+[-|–—]\s+")
_COUNT = re.compile(r"^\(\d+\)\s*")


def _native(app: str | None, bundle: str | None) -> Hint | None:
    if bundle:
        for hint in HINTS:
            if bundle in hint.bundles:
                return hint
    name = (app or "").strip().casefold()
    for hint in HINTS:
        if name and name in hint.apps:
            return hint
    return None


def _site(page_title: str | None) -> tuple[str, ...]:
    if not page_title:
        return ()
    ending = _COUNT.sub("", _SEPARATOR.split(page_title.strip())[-1]).strip().casefold()
    for hint in HINTS:
        if ending in hint.sites:
            return hint.lines
    return ()


def app_hints(
    app: str | None, bundle: str | None = None, page_title: str | None = None
) -> tuple[str, ...]:
    """Up to three short facts for the front app, or for the page when it is a browser."""
    hint = _native(app, bundle)
    if hint is None:
        return ()
    if hint.browser:
        return _site(page_title) or hint.lines
    return hint.lines


def tips(app: str | None, lines: tuple[str, ...]) -> list[str]:
    """The prompt line for the front app's facts, or none."""
    return [f"Tips for {app}: " + "; ".join(lines)] if lines else []
