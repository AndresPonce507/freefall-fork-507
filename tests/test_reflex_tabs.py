"""Reflex: an open tab by its name or its site, and a menu item with no shortcut."""

from freefall.elements import ElementTable
from freefall.reflex import Reflex, clauses, find


def _screen(*roles_and_names: tuple[str, str]) -> ElementTable:
    elements = {
        n: {"role": role, "title": name, "x": 10 * n, "y": 10, "w": 80, "h": 20}
        for n, (role, name) in enumerate(roles_and_names, 1)
    }
    return ElementTable("t1", 1, 1440, 900, elements)


def test_go_to_a_site_presses_its_open_tab_not_a_new_one():
    tabs = _screen(("AXTab", "Inbox (3) - ana@example.com - Gmail"), ("AXTab", "Roast Fish Recipe - YouTube"),
                   ("AXLink", "YouTube Home"))
    assert find("go to gmail", table=tabs, size=(1440, 900), app="Google Chrome") == Reflex(("press #1",), "element", True)
    assert find("click on the youtube tab", table=tabs, size=(1440, 900), app="Google Chrome") == Reflex(("press #2",), "element", True)
    assert find("go to github", table=tabs, size=(1440, 900), app="Google Chrome").kind == "instant"  # no such tab: it opens
    old = _screen(("AXTab", "New Tab"), ("AXTab", "Chats - WhatsApp"))
    assert find("open a new tab", table=old, size=(1440, 900), app="Google Chrome") == Reflex(("press cmd+t",), "instant", True)
    assert find("open whatsapp", table=old, size=(1440, 900), app="Google Chrome").kind == "instant"  # the app, not a page
    assert clauses("new tab and then go to youtube") == ["new tab", "open youtube"]  # in the new tab, not the one that shows it
    assert clauses("new tab then go to the next result") == ["new tab", "go to the next result"]
    two = _screen(("AXTab", "Inbox - Gmail"), ("AXTab", "Sent - Gmail"))
    assert find("go to gmail", table=two, size=(1440, 900), app="Google Chrome").kind == "instant"  # two: not a guess


def test_a_menu_item_with_no_shortcut_runs_by_its_path():
    menu = [{"path": ["File", "Export as PDF…"], "keys": None, "enabled": True},
            {"path": ["File", "Delete Account…"], "keys": None, "enabled": True},
            {"path": ["History", "Show All History"], "keys": None, "enabled": True}]
    assert find("export as pdf", menu=menu) == Reflex(('menu "File > Export as PDF…"',), "menu", False)
    assert find("show all history", menu=menu) is None  # History and Bookmarks are the page's own lists
    assert find("delete account", menu=menu) is None  # a risky name goes on to the guard
