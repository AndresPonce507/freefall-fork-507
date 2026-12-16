from test_offline_gate import full, table, verdict

from freefall.commands import parse_line
from freefall.safety.offline import offline_verdict


def field(role, name, **kw):
    return {"n": 1, "role": role, "x": 10, "y": 10, "w": 200, "h": 40, "title": name, "focused": True, **kw}


def button(n, name):
    return {"n": n, "role": "AXButton", "x": 300, "y": 10 * n, "w": 50, "h": 20, "title": name}


GMAIL, CLAUDE = field("AXTextArea", "Message Body"), field("AXTextArea", "Message Claude")
ROWS = {  # name: (his step, the field, the app, the page title, whether a listed Send/Invite/OK would be near it)
    "claude": ("press shift+return", CLAUDE, "Claude", "", False),
    "gmail": ("press return", GMAIL, "Google Chrome", "Inbox - Gmail", False),
    "gmail-shift": ("press shift+return", GMAIL, "Google Chrome", "Inbox - Gmail", False),
    "reminders": ("press return", field("AXTextField", "Title", value="Call mom"), "Reminders", "", True),
    "calendar": ("press return", field("AXTextField", "Title"), "Calendar", "", True),
    "to": ("press return", field("AXTextField", "To:"), "Messages", "", True),
    "finder-row": ("press return", field("AXRow", "report.pdf"), "Finder", "", True),
    "finder-name": ("press return", field("AXTextField", "Name", value="invoice.pdf"), "Finder", "", True),
}


def run(row, *more, title=None):
    line, box, app, page, _ = ROWS[row]
    return full(line, box, *more, app=app, title=page if title is None else title)


def test_a_return_that_only_adds_a_line_an_item_or_a_name_runs_with_no_countdown():
    for row in ROWS:
        assert (run(row).action, run(row).auto) == ("allow", False), row


def test_each_row_still_asks_when_a_send_is_near_or_the_page_holds_money():
    for row, (*_, near) in ROWS.items():
        for extra in ([button(9, name) for name in ("Send", "Invite", "OK")] if near else [None]):
            assert run(row, *([extra] if extra else []), title=None if near else "Checkout - Pay now").action == "confirm", (row, extra)


def test_the_keys_that_send_still_ask():
    asks = (("press cmd+return", GMAIL, "Google Chrome", "Inbox - Gmail"), ("press control+return", GMAIL, "Google Chrome", "Inbox - Gmail"),
            ("press return", GMAIL, "Google Chrome", "Docs"), ("press return", CLAUDE, "Claude", ""),  # Docs: the same label on a page that is not mail
            ("press shift+return", CLAUDE, "Messages", ""), ("press shift+return", CLAUDE, "Google Chrome", ""), ('type "a\\nb"', field("AXTextArea", "Message #general"), "Slack", ""),
            ("press shift+return", ROWS["calendar"][1], "Calendar", ""), ("press return", field("AXTextField", "Send to"), "Reminders", ""),  # a field named like a send
            ("press shift+return", field("AXTextField", "Add a message"), "Slack", ""))  # typed Slack text: the client may type a plain Return; a one-line input submits on Enter
    for line, box, app, title in asks:
        assert verdict(line, box, app=app, title=title) == "confirm", (line, app, title)
    assert verdict("press return", ROWS["to"][1], app="Messages", after='click 500 500 "To"') == "confirm"  # a name, not a listed field


def test_finder_return_with_a_sheet_open_or_a_cut_list_asks():
    for row in ("finder-row", "finder-name"):
        assert run(row, button(8, "Replace"), button(9, "Keep Both")).action == "confirm", row
    t = table(ROWS["finder-row"][1])
    t.truncated = True
    assert offline_verdict(parse_line("press return", elements=t), app="Finder", table=t, after=None, menu=()).action == "confirm"
