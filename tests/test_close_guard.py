"""Closing or quitting asks (a plain question, no countdown) only where work would be lost with no save dialog from macOS."""
import pytest
from test_offline_gate import el, steps

CHROME, MEET = "Google Chrome", "Meet - abc-defg-hij - Google Chrome"


def box(name="Message", value="", role="AXTextArea", **kw):
    return {**el(1, role, name, x=10, y=10, w=200, h=40), "focused": True, **({"value": value} if value else {}), **kw}


def last(lines, *els, **kw):
    return steps(lines, *els, **kw)[-1]


@pytest.mark.parametrize(("app", "line", "title"), [
    ("FaceTime", "press cmd+w", ""), ("zoom.us", "press cmd+q", ""), ("Microsoft Teams", "press cmd+w", ""),
    (CHROME, "press cmd+w", MEET), ("WhatsApp", "press cmd+w", "WhatsApp video call"),  # a call in a browser's or WhatsApp's title
    ("Terminal", "press cmd+q", ""), ("iTerm2", "press cmd+w", ""), ("Ghostty", "press cmd+w", ""),  # "close tab", said in a terminal, is cmd+w
    ("Code", "press cmd+q", ""), ("Cursor", "press cmd+shift+w", ""),
])
def test_closing_a_call_or_a_running_terminal_asks(app, line, title):
    assert last([line], app=app, title=title) == "confirm"


@pytest.mark.parametrize(("app", "title", "field"), [
    ("Sublime Text", "notes.txt — Edited", None), ("Xcode", "● main.py — project", None), ("Code", "*todo.md", None),
    (CHROME, "Inbox", box("Message Body", "Hi Ana, about the")),  # a half-written Gmail reply
    ("Claude", "", box("Reply", "draft of my prompt")), ("Messages", "", box("iMessage", "see you at")),
])
def test_closing_with_unsent_words_asks(app, title, field):
    for line in ("press cmd+q", "press cmd+w"):
        assert last([line], *([field] if field else []), app=app, title=title) == "confirm"
    assert steps(['type "hello there"', "press cmd+w"], box(), app=CHROME)[-1] == "confirm"  # typed a moment ago, the list may be older


@pytest.mark.parametrize(("app", "line", "title", "field"), [
    (CHROME, "press cmd+w", "Inbox", box("Message Body")),  # an empty message box
    (CHROME, "press cmd+w", "Inbox", box("Search", "cheap flights", "AXSearchField")),
    (CHROME, "press cmd+w", "Docs", box("Address and search bar", "https://a.com", "AXTextField")),
    ("Claude", "press cmd+q", "", box("Reply", "Reply to Claude", placeholder="Reply to Claude")),  # the grey hint is no draft
    (CHROME, "press cmd+w", "Edited by Ana - Docs", None), ("Code", "press cmd+w", "app.py", None),
    ("Mail", "press cmd+q", "Re: lunch — Edited", box("Body", "dear Ana")), ("Notes", "press cmd+w", "*Shopping", None),
    ("TextEdit", "press cmd+q", "Untitled — Edited", None), ("Pages", "press cmd+w", "Report — Edited", None),
    ("Preview", "press cmd+q", "scan.pdf — Edited", None), ("Finder", "press cmd+w", "", None),
    ("System Settings", "press cmd+q", "General", box("Name", "my mac", "AXTextField")),
    (None, "press cmd+q", "Untitled — Edited", box("Message", "hello")),  # an app it cannot name: as before, silent
])
def test_closing_an_ordinary_tab_or_window_does_not(app, line, title, field):
    assert last([line], *([field] if field else []), app=app, title=title) == "allow"


QUIT = [{"path": ["Terminal", "Quit Terminal"], "keys": "cmd+q", "enabled": True},
        {"path": ["File", "Close Window"], "keys": "cmd+opt+w", "enabled": True}]
CLOSERS = ("Quit", "Close Window", "Close Tab", "Close All", "Salir", "Cerrar ventana", "Cerrar pestaña", "close button")


def test_a_quit_said_or_pressed_is_judged_the_same():
    for line in ("press cmd+q", "press rightcmd+q", "press cmd+option+q", "press cmd+option+w", 'menu "Terminal > Quit Terminal"',
                 'menu "File > Close Window"', 'click 20 20 "Close Tab"'):
        assert last([line], app="Terminal", menu=QUIT) == "confirm", line
    assert steps(["hold cmd", "press q"], app="Terminal")[-1] == "confirm"  # a held modifier joins the key
    for name in CLOSERS:
        for how in ("press #1", "click 20 20"):
            assert last([how], el(1, "AXMenuItem", name, x=10, y=10, w=50, h=20), app="Zoom") == "confirm", name
    assert last(["press ctrl+shift+x"], app="Terminal", menu=[{"path": ["File", "Close Tab"], "keys": "ctrl+shift+x", "enabled": True}]) == "confirm"
    assert last(["press cmd+t"], app="Terminal") == "allow"  # only a close asks
