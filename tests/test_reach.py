"""`find file "name"` and `menu "File > Export as PDF…"`: what the guard says about them."""
import asyncio

from freefall.commands import parse_line
from freefall.decide.base import Answer
from freefall.elements import parse_table
from freefall.safety.gate import SafetyGate
from freefall.safety.offline import offline_verdict

MENU = [
    {"path": ["File", "Export as PDF…"], "keys": "", "enabled": True},
    {"path": ["File", "Send Invoice"], "keys": "", "enabled": True},
    {"path": ["Apple", "About This Mac"], "keys": "", "enabled": True},
]


def guard(line, menu=MENU):
    cmd = parse_line(line)
    offline = offline_verdict(cmd, app="Pages", table=None, after=None, menu=menu).action
    gate = asyncio.run(SafetyGate(None, mode="mutating").check(cmd, None, "", menu=menu)).action
    assert offline == gate, line  # the same answer with and without a checker
    return gate


def test_the_guard_reads_a_file_search_judges_a_menu_item_by_its_name_and_never_runs_apple():
    assert guard('find file "invoice"') == "allow"
    assert guard('menu "file > export as pdf..."') == "allow"
    assert guard('menu "File > Send Invoice"') == "confirm"  # its real name says it sends
    assert guard('menu "File > Not In The Snapshot"') == "confirm"  # never judged, so it asks
    assert guard('menu "Apple > About This Mac"') == "deny"
    assert guard('menu "Apple>Shut Down…"', menu=()) == "deny"


class Risky:  # an online checker that calls everything risky
    name = "online"

    async def decide(self, *a, **k):
        return [Answer("risk", "score", score=4)]


def test_a_menu_run_is_risk_checked_like_pressing_the_same_item():
    menu = [{"path": ["Shortcut", "Run"], "keys": "", "enabled": True}]
    item = {"n": 1, "role": "AXMenuItem", "title": "Run", "x": 10, "y": 10, "w": 50, "h": 20}
    t = parse_table({"table": "t1", "frame_seq": 1, "frame": [400, 300], "elements": [item]})
    gate = SafetyGate(Risky(), timeout_s=0.5)
    pressed = asyncio.run(gate.check(parse_line("press #1", elements=t), None, "", table=t, menu=menu)).action
    by_path = asyncio.run(gate.check(parse_line('menu "Shortcut > Run"'), None, "", menu=menu)).action
    assert pressed == by_path == "confirm"


def test_a_menu_run_is_judged_by_every_title_on_its_path():
    menu = [{"path": ["Mailbox", "Erase Deleted Items", "In All Accounts"], "keys": "", "enabled": True}]
    cmd = parse_line('menu "Mailbox > Erase Deleted Items > In All Accounts"')
    assert offline_verdict(cmd, app="Mail", table=None, after=None, menu=menu).action == "confirm"
