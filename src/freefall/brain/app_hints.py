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
        lines=(
            "cmd+n adds a new event",
            "a new event's title takes plain words like \"Lunch tomorrow at 1pm\" and fills in the time",
        ),
    ),
    Hint(
        apps=("notes",),
        bundles=("com.apple.Notes",),
        lines=(
            "cmd+n starts a new note; cmd+down jumps to the end of the open note",
            "cmd+option+f searches all notes",
            "return in the notes list starts typing in the selected note",
        ),
    ),
    Hint(
        apps=("reminders",),
        bundles=("com.apple.reminders",),
        lines=(
            "cmd+n starts a new reminder",
            "cmd+shift+n starts a new list",
            "cmd+i shows the selected reminder's details (date and time)",
        ),
    ),
    Hint(
        apps=("finder",),
        bundles=("com.apple.finder",),
        lines=(
            "cmd+shift+n makes a new folder; return renames the selected item",
            "to move an item: cmd+c on it, then cmd+option+v in the target folder (do not drag)",
            "cmd+shift+g goes to a folder path",
        ),
    ),
    Hint(
        apps=("keynote",),
        bundles=("com.apple.iWork.Keynote",),
        lines=("cmd+shift+n adds a new slide", "cmd+option+p plays the slideshow; escape ends it"),
    ),
    Hint(
        apps=("numbers",),
        bundles=("com.apple.iWork.Numbers",),
        lines=("tab moves to the next cell on the right", "menu \"Insert > Chart\" adds a chart"),
    ),
    Hint(
        apps=("photos",),
        bundles=("com.apple.Photos",),
        lines=(
            "cmd+f searches the library",
            "return edits the selected photo, and return again is Done",
            "cmd+c copies the selected photo",
        ),
    ),
    Hint(
        apps=("preview",),
        bundles=("com.apple.Preview",),
        lines=(
            "cmd+f opens the find bar, which shows how many matches there are; return goes to the next",
            "cmd+shift+a shows the markup toolbar",
        ),
    ),
    Hint(
        apps=("messages",),
        bundles=("com.apple.MobileSMS",),
        lines=("cmd+n starts a new message", "cmd+f searches the conversations", "cmd+v pastes a copied photo"),
    ),
    Hint(
        apps=("code", "visual studio code"),
        bundles=("com.microsoft.VSCode",),
        lines=("cmd+p opens a file by name", "cmd+shift+p opens the command palette", "ctrl+backtick shows the terminal"),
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
        sites=("google slides",),
        lines=(
            "press the Slide menu, then New slide, to add a slide; cmd+m would minimize Chrome",
            "cmd+return presents; escape ends it",
        ),
    ),
    Hint(
        sites=("google sheets",),
        lines=(
            "option+/ searches the menus by name",
            "to go to a cell, press the Name box left of the formula bar, type B7, press return",
            "cmd+shift+v pastes values only",
        ),
    ),
    Hint(
        sites=("youtube",),
        lines=(
            "k plays or pauses; j goes back 10 s, l ahead 10 s",
            "f full screen; m mutes",
            "shift+n plays the next video",
        ),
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
