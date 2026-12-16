"""On a YouTube page its own keys and its own search run at once, with no model; anywhere else nothing changes."""

from freefall.commands import parse_line
from freefall.elements import ElementTable
from freefall.reflex import Reflex, find
from freefall.safety.offline import offline_verdict

SIZE = (1440, 900)
WATCH = "Lofi beats - YouTube - Google Chrome"


def _said(text, title=WATCH, *els, app="Google Chrome"):
    table = ElementTable("t", 1, *SIZE, dict(enumerate(els, 1)), title=title)
    return find(text, table=table, menu=(), size=SIZE, app=app)


def test_youtube_keys_are_the_players_own_and_the_guard_lets_them_run():
    assert _said("full screen") == Reflex(("press f",), "instant", True)
    assert _said("skip ahead").lines == ("press l",)
    assert _said("next video").lines == ("press shift+n",)
    assert _said("full screen", "Lofi beats").lines == ("press control+cmd+f",)  # any other page: the window
    for keys in ("f", "l", "shift+n"):
        assert offline_verdict(parse_line(f"press {keys}"), app="Google Chrome", table=None, after=None, menu=()).action == "allow"


def test_a_focused_text_field_keeps_the_letters_out_of_it():
    box = {"role": "AXTextField", "title": "Search", "focused": True, "x": 5, "y": 5, "w": 50, "h": 20}
    assert _said("skip ahead", WATCH, box) is None
    assert _said("full screen", WATCH, box).lines == ("press control+cmd+f",)


def test_search_on_youtube_opens_youtube_results():
    url = 'open "https://www.youtube.com/results?search_query=lofi+music"'
    assert _said("search for lofi music").lines == (url,)
    assert _said("search lofi music").lines == (url,)
    assert _said("search for lofi music", "Lofi beats").lines == ('open "https://www.google.com/search?q=lofi+music"',)


def test_words_that_mean_something_else_stay_theirs():
    assert _said("search the page").lines == ("press cmd+f",)
    assert _said("search lofi on google").lines == ('open "https://www.google.com/search?q=lofi"',)
    assert _said("search it") is None
    assert [_said(w).lines for w in ("go back", "skip")] == [("press cmd+[",), ("press nexttrack",)]  # not 10 seconds, not the next video
