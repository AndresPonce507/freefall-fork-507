"""App hints: short facts about the apps he uses, for the planner."""

import pytest

from freefall.brain.app_hints import HINTS, app_hints


def test_an_app_gives_its_lines():
    mail = app_hints("Mail", bundle="com.apple.mail")
    assert "press the Send button to send the email" in mail
    assert not any(
        "cmd+shift+d" in line for line in mail
    )  # the guard asks for that shortcut
    assert app_hints("Notes") != ()


@pytest.mark.parametrize(
    "app, bundle",
    [("Calendario", "com.apple.iCal"), ("Calendar", "com.apple.iCal")],
)
def test_the_bundle_decides_for_a_localised_name(app, bundle):
    assert app_hints(app, bundle=bundle) == app_hints(
        "Calendar", bundle="com.apple.iCal"
    )
    assert app_hints(app, bundle=bundle) != ()


def test_a_browser_page_gives_the_page_lines_not_the_browsers():
    gmail = app_hints(
        "Google Chrome", bundle="com.google.Chrome", page_title="Inbox (3) - Gmail"
    )
    assert gmail == app_hints(
        "Google Chrome", bundle="com.google.Chrome", page_title="Gmail"
    )
    assert gmail != app_hints("Google Chrome", bundle="com.google.Chrome")


def test_a_browser_without_a_page_title_gives_the_browsers_lines():
    lines = app_hints("Google Chrome", bundle="com.google.Chrome")
    assert lines != ()
    assert (
        app_hints("Google Chrome", bundle="com.google.Chrome", page_title="") == lines
    )


def test_a_page_title_naming_another_app_does_not_match_it():
    title = "Slack pricing - Google Search"
    assert app_hints("Google Chrome", bundle="com.google.Chrome", page_title=title) == (
        app_hints("Google Chrome", bundle="com.google.Chrome")
    )


def test_whatsapp_as_an_app_gives_nothing_but_as_a_page_gives_its_lines():
    assert app_hints("WhatsApp") == ()
    web = app_hints(
        "Google Chrome", bundle="com.google.Chrome", page_title="(2) WhatsApp"
    )
    assert web != ()
    assert web != app_hints("Google Chrome", bundle="com.google.Chrome")


def test_an_unknown_app_gives_none():
    assert app_hints("Zzz Tool") == ()
    assert app_hints(None) == ()


def test_never_more_than_three_lines_of_120_characters():
    for hint in HINTS:
        assert len(hint.lines) <= 3
        assert all(len(line) <= 120 for line in hint.lines)
    for app, bundle in [("Mail", "com.apple.mail"), ("Notes", None), ("Slack", None)]:
        lines = app_hints(app, bundle=bundle)
        assert len(lines) <= 3
        assert all(len(line) <= 120 for line in lines)


_CHROME = ("Google Chrome", "com.google.Chrome")
WAYS = [
    ("Keynote", "com.apple.iWork.Keynote", None, "cmd+shift+n"),
    ("Numbers", "com.apple.iWork.Numbers", None, "tab"),
    ("Photos", "com.apple.Photos", None, "return"),
    ("Preview", "com.apple.Preview", None, "cmd+f"),
    ("Messages", "com.apple.MobileSMS", None, "cmd+n"),
    ("Code", "com.microsoft.VSCode", None, "cmd+p"),
    (*_CHROME, "Deck - Google Slides", "cmd+m"),
    (*_CHROME, "Budget - Google Sheets", "option+/"),
    (*_CHROME, "(2) Song - YouTube", "shift+n"),
    ("Finder", "com.apple.finder", None, "cmd+option+v"),
    ("Notes", "com.apple.Notes", None, "cmd+down"),
    ("Reminders", "com.apple.reminders", None, "cmd+i"),
    ("Calendar", "com.apple.iCal", None, "plain words"),
]


def test_each_app_and_site_teaches_its_own_way():
    for app, bundle, title, word in WAYS:
        lines = app_hints(app, bundle=bundle, page_title=title)
        assert any(word in line for line in lines), (app, title)


def test_terminal_gets_no_hint_and_no_line_ends_in_a_backtick_key():
    assert app_hints("Terminal", bundle="com.apple.Terminal") == ()
    assert not any("`" in line for hint in HINTS for line in hint.lines)
