import json
from dataclasses import asdict
from pathlib import Path

from freefall.command_readers import READERS
from freefall.commands import (
    VERB_ALIASES,
    LineParser,
    Rejected,
    closed_name,
    describe_command,
    grid_to_frame,
    parse_all,
    parse_line,
)

MSG = "a click name is one quoted text of at most 80 printable characters"
CASES = json.loads((Path(__file__).parents[1] / "protocol" / "commands.cases.json").read_text())["cases"]
TABLE = {n: {"role": "AXButton"} for n in range(1, 10)}


def read(line, w=None, h=None, table=True):
    p = parse_line(line, width=w, height=h, elements=TABLE if table else None)
    if p is None or isinstance(p, Rejected):
        return p and p.reason
    args = {k: v for k, v in p.args.items() if k not in ("element", "table")}
    return [p.verb, asdict(args["named"]) if p.verb == "named" else args]


def test_every_line_of_the_shared_list_is_read_the_same_way_by_the_engine():
    wrong = [(c["line"], got, c["want"]) for c in CASES
             if (got := read(c["line"], c.get("w"), c.get("h"), c.get("table", True))) != c["want"]]
    assert wrong == []


def test_every_verb_of_the_engine_has_a_case_in_the_shared_list():
    words = {w for c in CASES for w in c["line"].lower().split()[:1]}
    assert (set(READERS) | set(VERB_ALIASES)) - words == set()


def test_incremental_parser_emits_only_complete_lines():
    p = LineParser(width=1280, height=800)
    assert p.feed("click 1") == []
    assert p.feed("0 20\npre") and p.buffer == "pre"
    out = p.feed('ss return\ntype "a')
    assert [c.verb for c in out] == ["press"]
    out = p.feed('b"\n')
    assert out[0].args["text"] == "ab"
    assert p.flush() == []


def test_code_fences_and_flush():
    text = "```\nclick 1 2\npress return\n```\ndone \"ok\""
    out = parse_all(text)
    assert [c.verb for c in out] == ["click", "press", "done"]
    assert [c.index for c in out] == [0, 1, 2]


def test_click_takes_a_name():
    c = parse_line('click 5 6 right x2 "Envíar \\"now\\""')
    assert c.args == {"x": 5, "y": 6, "button": "right", "count": 2, "name": 'Envíar "now"'}
    assert c.raw == "click 5 6 right x2"  # the Mac reads the line, and it knows no names
    d = parse_line("double 3 4 'Don\\'t   go'")
    assert (d.verb, d.args["name"], d.raw) == ("double", "Don't go", "double 3 4")
    assert "name" not in parse_line('click 5 6 ""').args and "name" not in parse_line("click 5 6").args
    assert grid_to_frame(parse_line('double 500 500 "Go"'), 1000, 800).args["name"] == "Go"
    assert read('click 5 6 "' + "a" * 81 + '"') == MSG
    assert read('click 5 6 "x\u200by"') == MSG
    assert read('Click the "Apply" button') is None
    assert '"Send"' in describe_command(parse_line('click 5 6 "Send"'))  # the countdown pill says what is clicked


def test_a_named_line_is_whole_at_its_closing_quote_and_no_other_line_is():
    whole, cut = ('open "Safari"', 'press checkbox "Bluetooth"', 'find file "tax"', 'menu "File > Open"'), ('open "Safa', 'open "A" "B"', 'say "Hi"', 'type "ab"', 'wait for "Done" 5')
    assert all(map(closed_name, whole)) and not any(map(closed_name, cut))
