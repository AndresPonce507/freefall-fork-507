"""Reflex: a spoken request answered from the screen, with no model."""

from freefall.elements import ElementTable
from freefall.reflex import Reflex, clauses, find


def _screen(*roles_and_names: tuple[str, str]) -> ElementTable:
    elements = {
        n: {"role": role, "title": name, "x": 10, "y": 10 * n, "w": 80, "h": 20}
        for n, (role, name) in enumerate(roles_and_names, 1)
    }
    return ElementTable("t1", 1, 1440, 900, elements)


def test_spoken_name_finds_the_right_button():
    screen = _screen(("AXButton", "Reply"), ("AXButton", "Forward"))
    assert find("click reply", table=screen) == Reflex(("press #1",), "element", False)


def test_two_equally_good_names_give_none():
    screen = _screen(("AXButton", "Send"), ("AXRow", "Send"))
    assert find("press send", table=screen) is None


def test_a_word_never_matches_its_opposite():
    assert find("click unsubscribe", table=_screen(("AXButton", "Subscribe"))) is None
    assert find("mark as unread", table=_screen(("AXButton", "Mark as Read"))) is None
    assert find("go to deleted", table=_screen(("AXButton", "Delete"))) is None
    assert find("click arhcive", table=_screen(("AXButton", "Archive"))) == Reflex(("press #1",), "element", False)
    assert find("click archve", table=_screen(("AXButton", "Archive"))) == Reflex(("press #1",), "element", False)


def test_plain_text_and_headings_are_never_pressed():
    assert find("click wifi", table=_screen(("AXStaticText", "Wi-Fi"), ("AXCheckBox", ""))) is None
    assert find("open invoices", table=_screen(("AXHeading", "Invoices"))) is None


def test_request_that_needs_thinking_gives_none():
    screen = _screen(("AXButton", "Reply"))
    assert find("reply saying yes", table=screen) is None


def test_menu_name_gives_its_shortcut():
    menu = [{"path": ["File", "New Note"], "keys": "cmd+n", "enabled": True}]
    assert find("new note", menu=menu) == Reflex(("press cmd+n",), "menu", False)
    assert find("new note", table=_screen(("AXButton", "New Note")), menu=menu) == Reflex(("press #1",), "element", False)
    assert find("new note", menu=[{**menu[0], "keys": "cmd+n\npress #3"}]) is None
    risky = [{"path": ["Message", "Send"], "keys": "shift+cmd+d", "enabled": True}]
    assert find("send", menu=risky) is None


def test_menu_shortcut_runs_only_when_the_guard_would_allow_it():
    for name in ("Confirm", "Submit", "Approve", "Eliminar", "Enviar", "ELIMINAR", "Éliminar…", "Sign Out"):
        menu = [{"path": ["File", name], "keys": "cmd+k", "enabled": True}]
        assert find(name.lower(), menu=menu) is None, name
    assert find("zoom in", menu=[{"path": ["View", "Zoom In"], "keys": "cmd+=", "enabled": True}]) == Reflex(
        ("press cmd+=",), "menu", False)


def test_searching_types_his_own_words():
    field = _screen(("AXSearchField", "Search"))
    assert find("search for José", table=field) == Reflex(('type #1 "José"',), "element", False)
    assert find("search for salt and pepper", table=field) == Reflex(('type #1 "salt and pepper"',), "element", False)
    assert find("search for salt and open mail", table=field) is None
    assert find("click To", table=_screen(("AXTextField", "To"))) == Reflex(("focus #1",), "element", True)


def test_search_in_app_types_only_the_query():
    from freefall.server.listen import Screen, step

    def typed(text, app="Notes"):
        return list(step(text, Screen(640, 400, _screen(("AXSearchField", "Search")), (), app)).lines)

    assert typed("Search for dune in my notes.") == ['type #1 "dune"']
    assert typed("search for dune in Notes") == ['type #1 "dune"']
    assert typed("search for notes in Notes") == ['type #1 "notes"']
    assert typed("search for dune in Mail") == ['type #1 "dune in Mail"']  # Mail is not the app in front


def test_clauses_split_on_then():
    assert clauses("open Notes then make a new note") == ["open Notes", "make a new note"]
    for text in ("if it's unread then archive it", "wait until it finishes, then click send", "Do not send, then stop"):
        assert clauses(text) == [text]
