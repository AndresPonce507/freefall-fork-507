"""One matcher: `reflex.find` tries the instant command first, then the screen."""

from freefall.elements import ElementTable
from freefall.reflex import find

SIZE = (1440, 900)
TABLE = ElementTable("t1", 1, 1440, 900, {1: {"role": "AXButton", "title": "Reply", "x": 10, "y": 10, "w": 80, "h": 20}})


def answer(text: str, **screen) -> list | None:
    found = find(text, **screen)
    return found and [list(found.lines), found.early, found.why]


def test_find_tries_instant_first_then_the_screen():
    assert answer("okay scroll down", size=SIZE)[1] is True  # instant: a leading filler is dropped
    assert answer("click here", size=SIZE)[2]  # instant, cannot run: no pointer
    assert answer("press Reply", size=SIZE, table=TABLE) == [["press #1"], False, ""]  # the screen
    assert answer("open invoices") is None  # no size: screen only
