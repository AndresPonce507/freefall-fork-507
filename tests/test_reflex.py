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
    bar = _screen(("AXTextField", "Address and search bar"))
    assert find("search for Panama weather", table=bar, app="Google Chrome").lines == ('type #1 "Panama weather"', "press return")
    assert find("search for example.com", table=bar, app="Google Chrome").lines == ('type #1 "example.com"',)
    assert find("search for Panama weather", table=field, app="Notes").lines == ('type #1 "Panama weather"',)
    assert find("search for lunch", table=_screen(("AXTextField", "Search message")), app="Safari").lines == ('type #1 "lunch"',)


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


def _menu(*items: tuple[str, str]) -> list[dict]:
    return [{"path": ["File", name], "keys": keys, "enabled": True} for name, keys in items]


def _press(n: int) -> Reflex:
    return Reflex((f"press #{n}",), "element", False)


def test_new_folder_never_opens_a_tab():
    menu = _menu(("New Tab", "cmd+t"), ("New Folder", "cmd+shift+n"), ("New Window", "cmd+n"))
    assert find("new folder", menu=menu) == Reflex(("press cmd+shift+n",), "menu", False)
    assert find("new tab", menu=menu) == Reflex(("press cmd+t",), "menu", False)
    assert find("new folder", menu=menu[:1]) is None
    assert find("new", menu=menu) is None
    assert find("close this tab", menu=_menu(("Close Window", "cmd+w"))) is None
    assert find("close tab", menu=_menu(("Close Window", "cmd+w"), ("Close Tab", "cmd+shift+w"))) == Reflex(
        ("press cmd+shift+w",), "menu", False)
    files = _screen(("AXButton", "Delete Folder"), ("AXButton", "Delete File"), ("AXButton", "New Tab"))
    assert find("delete file", table=files) == _press(2)
    assert find("delete the folder", table=files) == _press(1)
    assert find("new tab", table=files) == _press(3)


def test_the_kind_of_thing_he_names_is_not_part_of_its_name():
    sessions = _screen(("AXButton", "Jarvis MacBook"), ("AXButton", "Jarvis Mac mini"), ("AXRow", "Ana"))
    assert find("open the Jarvis MacBook session", table=sessions) == _press(1)
    assert find("um open the jarvis mac mini one", table=sessions) == _press(2)
    assert find("open the chat with Ana", table=sessions) == _press(3)
    assert find("abre el chat de Ana", table=sessions) == _press(3)
    assert find("open the file Ana", table=_screen(("AXRow", "Ana"), ("AXRow", "Ana Folder"))) == _press(1)
    assert find("open session", table=_screen(("AXButton", "Session"))) == _press(1)
    assert find("new chat", table=_screen(("AXButton", "New chat with files"), ("AXButton", "New chat"))) == _press(2)
    assert find("send the file", table=_screen(("AXButton", "Send"))) is None
    assert find("close this tab", table=_screen(("AXButton", "Close"))) is None


def test_everyday_words_find_the_button_with_another_name():
    mail = _screen(("AXButton", "Get New Mail"), ("AXButton", "New Message"), ("AXButton", "Archive"), ("AXButton", "Delete"))
    assert [find(t, table=mail) for t in ("check mail", "new email", "archive this email", "delete this email")] == [
        _press(1), _press(2), _press(3), _press(4)]
    assert find("archive this email", table=_screen(("AXButton", "Delete"))) is None
    assert find("delete this email", table=_screen(("AXButton", "Delete Folder"))) is None
    assert find("compose a new email", table=_screen(("AXButton", "Compose"))) == _press(1)
    assert find("revisa el correo", table=_screen(("AXButton", "Obtener correo nuevo"))) == _press(1)
    menu = _menu(("Reload This Page", "cmd+r"), ("Enter Full Screen", "control+cmd+f"), ("Settings…", "cmd+,"))
    assert find("refresh", menu=menu) == Reflex(("press cmd+r",), "menu", False)
    assert find("full screen", menu=menu) == Reflex(("press control+cmd+f",), "menu", False)
    assert find("preferences", menu=menu) == Reflex(("press cmd+,",), "menu", False)
    app = (1440, 900)
    here = _screen(("AXButton", "Settings"))
    assert find("open settings", table=here, size=app) == _press(1)
    assert find("open settings", menu=menu, size=app, app="Notes") == Reflex(("press cmd+,",), "menu", False)
    assert find("open settings", menu=menu, size=app, app="Finder").kind == "instant"
    assert find("open system settings", table=here, menu=menu, size=app).kind == "instant"


def test_two_that_fit_equally_go_to_claude():
    sessions = _screen(("AXButton", "Jarvis MacBook"), ("AXButton", "Jarvis Mac mini"))
    assert find("open the Jarvis session", table=sessions) is None
    assert find("open the first one", table=sessions) is None
    assert find("open the first one", table=_screen(("AXButton", "First"))) is None
    assert find("open the chat with Ana", table=_screen(("AXRow", "Ana"), ("AXButton", "Ana"))) is None
    assert find("new email", table=_screen(("AXButton", "Compose"), ("AXButton", "New Message"))) is None


# ------------------------------------------------------------- round 10: a short name
def test_a_short_name_finds_the_only_button_that_fits():
    people = _screen(("AXRow", "Ana"), ("AXRow", "Carlos Ruiz"), ("AXButton", "Send"))
    assert find("open carlos", table=people) == _press(2)
    assert find("carlos", table=people) is None  # a bare word is not a request
    assert find("open Carlos", table=_screen(("AXRow", "Carlos Ruiz"), ("AXRow", "Carlos Vega"))) is None
    assert find("open the invoice file", table=_screen(("AXRow", "invoice.pdf"), ("AXRow", "photo.jpg"))) == _press(1)
    sessions = _screen(("AXButton", "New session"), ("AXButton", "Jarvis Mac mini"), ("AXButton", "Freefall accuracy probe"))
    assert find("switch to the Freefall session", table=sessions) == _press(3)
    assert find("ábreme la sesión del Mac mini", table=sessions) == _press(2)
    assert find("start a new session", table=sessions) == _press(1)
    steps = _screen(("AXButton", "Start"), ("AXButton", "Start Over"), ("AXButton", "Start Free Trial"))
    assert find("start", table=steps) == _press(1)
    assert find("start", table=_screen(("AXButton", "Start Over"), ("AXButton", "Start Free Trial"))) is None
    assert [find(t, table=_screen(("AXButton", "Reply"))) for t in ("responde", "responder")] == [_press(1)] * 2
    assert find("deshacer", menu=_menu(("Undo", "cmd+z"))) == Reflex(("press cmd+z",), "menu", False)
    assert find("copia esto", menu=_menu(("Copy", "cmd+c"))) == Reflex(("press cmd+c",), "menu", False)
    assert [find(t, table=_screen(("AXButton", "Send"))) for t in ("enviar", "haz clic en enviar")] == [_press(1)] * 2


def test_loose_words_never_press_a_risky_button():
    assert find("click delete", table=_screen(("AXButton", "Delete Account"))) is None
    assert find("click delete account", table=_screen(("AXButton", "Delete Account"))) == _press(1)
    for name in ("Send Later", "Close Window", "Pay Invoice", "Log Out"):
        word = name.split()[0].lower()
        assert find(f"open {word}", table=_screen(("AXButton", name))) is None, name
    assert find("open later", table=_screen(("AXButton", "Send Later"))) is None
    assert find("open profile", table=_screen(("AXButton", "Profile Settings"))) == _press(1)  # a plain name is fine
