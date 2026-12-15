"""Shortcuts, clicks and menu runs that log out, restart, shut down or empty the trash ask him; quitting does not."""
import asyncio

import pytest

from freefall.commands import parse_line
from freefall.decide.base import Answer
from freefall.elements import parse_table
from freefall.safety.gate import SafetyGate
from freefall.safety.offline import offline_verdict


def ask(line, menu=(), table=None):
    return offline_verdict(parse_line(line, elements=table), app="Safari", table=table, after=None, menu=menu).action
@pytest.mark.parametrize(("keys", "title", "want"), [  # the menu the client sends has no Apple menu: Quit Safari is all it says
    ("shift+cmd+q", "Quit Safari", "confirm"), ("option+shift+cmd+q", "Quit Safari", "confirm"),
    ("shift+cmd+delete", "Quit Safari", "confirm"), ("option+shift+cmd+delete", "Quit Safari", "confirm"),
    ("ctrl+option+cmd+r", "Restart…", "confirm"), ("ctrl+option+cmd+s", "Shut Down…", "confirm"),
    ("ctrl+cmd+e", "Empty Bin", "confirm"), ("cmd+q", "Quit Safari", "allow"),
])
def test_shortcuts(keys, title, want):
    assert ask(f"press {keys}", [{"path": ["Safari", title], "keys": keys, "enabled": True}]) == want
@pytest.mark.parametrize(("title", "want"), [
    ("Log Out Alex…", "confirm"), ("Restart…", "confirm"), ("Shut Down…", "confirm"), ("Cerrar sesión…", "confirm"),
    ("Quit Safari", "allow"),
])
def test_clicked_menu_items(title, want):
    els = [{"n": 1, "role": "AXMenuItem", "x": 10, "y": 10, "w": 50, "h": 20, "title": title}]
    t = parse_table({"table": "t1", "frame_seq": 1, "frame": [400, 300], "elements": els})
    assert ask("press #1", table=t) == want
@pytest.mark.parametrize(("title", "want"), [("Quit Safari", "allow"), ("Log Out Alex…", "confirm")])
def test_menu_runs(title, want):
    assert ask(f'menu "Safari > {title}"', [{"path": ["Safari", title], "keys": "", "enabled": True}]) == want
@pytest.mark.parametrize("mode", ["mutating", "off"])
@pytest.mark.parametrize("line", ["press #1", "click 20 15"])
@pytest.mark.parametrize(("title", "want"), [
    ("Log Out Alex…", "confirm"), ("Restart…", "confirm"), ("Shut Down…", "confirm"), ("Cerrar sesión…", "confirm"),
    ("Quit Safari", "allow"),
])
def test_checker_score_cannot_loosen_an_ending_click(mode, line, title, want):
    class Online:  # calls everything safe
        name = "online"

        async def decide(self, *a, **k):
            return [Answer("risk", "score", score=0)]

    els = [{"n": 1, "role": "AXMenuItem", "x": 10, "y": 10, "w": 50, "h": 20, "title": title}]
    t = parse_table({"table": "t1", "frame_seq": 1, "frame": [400, 300], "elements": els})
    gate = SafetyGate(Online(), timeout_s=0.5, mode=mode)
    v = asyncio.run(gate.check(parse_line(line, elements=t), None, "", table=t, after=None, menu=(), app="Safari"))
    assert v.action == want
