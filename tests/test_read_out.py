"""Read-outs: a request for the words on screen gets the full text, commands keep the short list."""

import pytest

from freefall.brain import settle
from freefall.elements import parse_table

W, H = 1280, 800


def table(*els):
    return parse_table({"table": "t1", "frame_seq": 1, "frame": [W, H], "elements": list(els)})


def row(n, value=None, title=""):
    el = {"n": n, "role": "AXStaticText", "title": title, "x": 100, "y": 10 * n, "w": 300, "h": 10}
    return {**el, "value": value} if value else el


@pytest.mark.parametrize("task, reads", [
    ("Léeme el correo", True), ("Summarise this email", True), ("give me the gist", True),
    ("What’s in this message?", True), ("who sent this", True), ("what did Juan write", True),
    ("¿Qué me dijo Juan?", True), ("¿cuánto es la factura?", True), ("can you read me what Juan wrote?", True),
    ("can you open Mail?", False), ("¿puedes abrir Notas?", False), ("mark it as read", False),
    ("scroll down", False), ("resume the video", False), ("reply to Lee", False),
])
def test_questions_and_read_outs_are_told_apart_from_commands(task, reads):
    assert settle.asks_to_read(task) is reads


def test_a_long_text_arrives_whole_up_to_the_limits():
    assert "x" * 350 in table(row(1, "x" * 350)).lines(read=True)[0]
    assert "x" * 400 in table(row(1, "x" * 500)).lines(read=True)[0]
    assert "x" * 60 in table(row(1, "x" * 350)).lines()[0] and "x" * 61 not in table(row(1, "x" * 350)).lines()[0]
    nothing = table(row(1), row(2))
    assert nothing.lines(read=True) == nothing.lines()  # nothing left out, nothing extra said


def test_claude_is_told_when_the_read_out_text_was_cut_or_left_out():
    lines = table(row(1, title="Reply"), *[row(n, "y" * 400) for n in range(2, 17)]).lines(read=True)
    assert sum(line.count("y") for line in lines) == 6000  # the long texts first
    assert "Reply" not in lines[0] and lines[-1] == "(texts left out, no room: 1)"
    cut = table(*[row(n, "y" * 400) for n in range(1, 15)], row(15, "z" * 300), row(16, "w" * 200)).lines(read=True)
    assert cut[-1].endswith('"' + "w" * 100 + '…" @250,165') and len(cut) == 16  # cut, marked, no note


def test_the_list_for_a_command_is_unchanged():
    t = table({"n": 1, "role": "AXButton", "title": "Reply", "x": 10, "y": 20, "w": 40, "h": 20},
              {"n": 2, "role": "AXTextField", "title": "To", "value": "j" * 200, "x": 10, "y": 60, "w": 200, "h": 20,
               "enabled": False})
    assert t.lines() == ['#1 button "Reply" @30,30', '#2 textfield "To" = "' + "j" * 60 + '…" (disabled) @110,70']
