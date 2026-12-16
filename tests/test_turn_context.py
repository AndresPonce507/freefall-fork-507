import re

from freefall.brain.app_hints import app_hints
from freefall.brain.opening import opening
from freefall.config import Config
from freefall.elements import parse_table
from freefall.server.session import Session
from freefall.types import Frame


def test_the_tips_follow_the_app_in_front_and_the_other_hints_stay():
    s = Session(Config(provider="fake", decider="fake"))
    s.state["note"] = "kept"
    b = s.brain()
    s.front, s.front_hints = "Google Chrome", app_hints("Google Chrome", "com.google.Chrome")
    assert any(h.startswith("Tips for Google Chrome: ") for h in b._hints())
    s.front, s.front_hints = "Calendar", app_hints("Calendar", "com.apple.iCal")  # after open "Calendar"
    hints = "\n".join(b._hints())
    assert "Tips for Calendar: cmd+n adds a new event" in hints and "Chrome" not in hints and "kept" in hints


def test_a_turn_names_the_time_once_after_the_stable_part_and_tags_what_is_under_the_pointer():
    frame = Frame(b"", 128, 96, 0.0)
    table = parse_table({"table": "t", "frame_seq": 1, "frame": [128, 96], "elements": [{"n": 1, "role": "AXButton", "title": "Send", "x": 4, "y": 60, "w": 30, "h": 16}]})
    messages, _ = opening("x", frame, table, app="Mail", cursor_px=(10, 66))
    sent, record = messages[1].content, messages[1].record
    assert len(re.findall(r"^Now: \w{3} \d\d \w{3} \d{4} \d\d:\d\d \S+$", sent, re.MULTILINE)) == 1
    assert sent.index("Now: ") > sent.index("\n\n") and record.count("Now: ") == 1
    assert 'button "Send"' in sent and "(under the pointer)" in sent
