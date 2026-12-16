"""A search takes his whole sentence: no "me some" in it, no thing of the page in it, never run early, and a word he adds goes on with it."""
from types import SimpleNamespace

from freefall.elements import ElementTable
from freefall.reflex import find
from freefall.server import joins, listen

SIZE = (1440, 900)
WATCH = "Lofi beats - YouTube - Google Chrome"
BOX = {"role": "AXTextField", "title": "Search", "x": 5, "y": 5, "w": 50, "h": 20}


def _said(text, title=WATCH, app="Google Chrome", *els):
    return find(text, table=ElementTable("t", 1, *SIZE, dict(enumerate(els, 1)), title=title), menu=(), size=SIZE, app=app)


def _youtube(q):
    return (f'open "https://www.youtube.com/results?search_query={q}"',)


def test_me_some_and_a_are_no_part_of_what_is_searched():
    assert _said("find me some classic").lines == _youtube("classic")
    assert _said("find me a song by hardwell").lines == _youtube("song+by+hardwell")
    assert _said("busca me algo de hardwell").lines == _youtube("hardwell")
    assert _said("busca me algo de hardwell", "Notes", "Notes", BOX).lines[0] == 'type #1 "hardwell"'


def test_a_thing_on_the_page_is_no_search():
    for said in ("find the reply button", "find the settings tab", "find my last message"):
        assert _said(said) is None, said
    assert _said("search for the weeknd").lines == _youtube("the+weeknd")


def test_a_search_is_never_early_and_the_rest_still_is():
    assert _said("search lofi").early is False
    assert _said("search youtube for lofi", "Notes", "Notes").early is False
    assert _said("skip ahead").early is True


def test_on_youtube_find_me_runs_on_the_mac_from_any_app():
    for said in ("on YouTube find me some classic hard tracks", "find me some classic hard tracks on YouTube", "search YouTube for some classic hard tracks"):
        assert _said(said, "Notes", "Notes").lines == _youtube("classic+hard+tracks"), said


def _after(lines, said, ago=2.0):
    ran = listen.Request("x", tuple(lines), None, 90.0, 100.0, "done")
    s = SimpleNamespace(claude_ask=None, last_local=ran, clock=SimpleNamespace(now=lambda: 100.0 + ago))
    return joins.go_on(s, said, SimpleNamespace(uid="u", t0=100.0 + ago), "u")


def test_words_that_cannot_stand_alone_go_on_with_his_search():
    classic = _youtube("classic")
    assert _after(classic, "Hardwell") == "search youtube for classic Hardwell"
    assert _after(classic, "live at Tomorrowland") == "search youtube for classic live at Tomorrowland"
    assert _after(classic, "No, Hardwell") == "search youtube for Hardwell"
    assert _after(classic, "I meant Hardwell") == "search youtube for Hardwell"
    assert _after(_youtube("m%C3%BAsica+cl%C3%A1sica"), "de Hardwell") == "search youtube for música clásica de Hardwell"
    for same in ("scroll down", "what is that", "stop", "reply to Anna about the invoice please", "continue"):
        assert _after(classic, same) == same, same
    assert _after(classic, "Hardwell", ago=6.0) == "Hardwell"


def test_a_stop_word_or_a_no_said_after_a_search_stays_what_it_is():
    for same in ("wait", "never mind", "hold on", "espera", "para", "no, wait", "no cancel", "no espera", "first one", "back", "more", "send it", "delete it"):
        assert _after(_youtube("classic"), same) == same, same
