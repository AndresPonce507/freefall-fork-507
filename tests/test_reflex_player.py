"""A player's, a call's and an undo's own words run on the Mac at once, and hit the right control."""

from freefall.commands import parse_line
from freefall.elements import ElementTable
from freefall.reflex import Reflex, find
from freefall.safety.offline import offline_verdict

SIZE = (1440, 900)


def _screen(*named: tuple[str, str]) -> ElementTable:
    return ElementTable("t", 1, *SIZE, {n: {"role": role, "title": name, "x": 10, "y": 10 * n, "w": 80, "h": 20}
                                        for n, (role, name) in enumerate(named, 1)})


def _said(text, *named, app="Google Chrome", menu=()):
    return find(text, table=_screen(*named), menu=menu, size=SIZE, app=app)


def _press(n: int) -> Reflex:
    return Reflex((f"press #{n}",), "element", False)


def test_pause_presses_the_players_own_pause_button():
    assert _said("pause", ("AXButton", "Pause (k)")) == _press(1)
    assert _said("send it", ("AXButton", "Send (⌘Enter)")) == _press(1)  # the guard still reads the whole name
    assert _said("mándalo", ("AXButton", "Send")) == _press(1)


def test_skip_in_an_ad_presses_skip_ad_not_the_next_track():
    assert _said("skip", ("AXButton", "Settings"), ("AXButton", "Skip Ad")) == _press(2)
    assert _said("skip", ("AXLink", "Skip to main content")) is None
    assert _said("skip", ("AXButton", "Skip navigation"), ("AXButton", "Pause (k)")) is None  # not the player's Skip: the next track


def test_mute_in_a_call_presses_the_microphone_not_the_speakers():
    assert _said("mute", ("AXButton", "Mute"), app="zoom.us") == _press(1)
    assert _said("mute", ("AXButton", "Settings"), app="zoom.us") is None  # no blind speaker mute in a call: Claude


def test_play_on_playing_music_does_not_press_the_media_key():
    assert _said("play", ("AXButton", "Pause")) == Reflex((), "instant", False, "Already playing.")
    assert _said("play", ("AXButton", "Pause"), ("AXButton", "Play")) == _press(2)  # a Play is listed too: press it


def test_undo_picks_the_apps_own_undo_item():
    menu = [{"path": ["Edit", n], "keys": k, "enabled": True} for n, k in (("Undo Typing", "cmd+z"), ("Redo Typing", "shift+cmd+z"))]
    assert find("undo", menu=menu) == Reflex(("press cmd+z",), "menu", False)
    assert find("deshaz eso", menu=menu) == Reflex(("press cmd+z",), "menu", False)
    assert _said("undo", ("AXLink", "Undo"), menu=menu) == _press(1)  # Gmail's undo send on the page beats the menu's Undo Typing


def test_undo_send_runs_at_once_and_redo_keeps_its_verdict():
    def action(keys, name):
        return offline_verdict(parse_line(f"press {keys}"), app="Mail", table=None, after=None,
                               menu=[{"path": ["Edit", name], "keys": keys}]).action

    assert [action("cmd+z", n) for n in ("Undo Send", "Undo Delete", "Deshacer enviar")] == ["allow"] * 3
    assert action("cmd+z", "Undo & Delete Everything") != "allow"
    assert "allow" not in {action("cmd+z", n) for n in ("Undo Send аnd Pay", "Undo Log Out", "Undo Empty Trash")}
    assert action("shift+cmd+z", "Redo Delete") != "allow"
