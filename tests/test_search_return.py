import asyncio

from test_issues import tele
from test_names import el, table
from test_offline_gate import full
from test_server import DELETE, client, send, until

from freefall.brain.names import Named, bind
from freefall.elements import ElementStore
from freefall.telemetry import read_run

BOX = {"n": 1, "role": "AXComboBox", "x": 10, "y": 10, "w": 200, "h": 20, "title": "Search"}  # the rows below sit under it
at = lambda role, name, y=32, x=12, w=190, h=18: {"n": 2, "role": role, "x": x, "y": y, "w": w, "h": h, "title": name, "focused": True}
ret = lambda *more, field=BOX, app="Google Chrome", typed='type #1 "hardwell"': full("press return", field, *more, app=app, after=typed).action


def test_a_search_return_runs_with_no_countdown_when_the_cursor_is_in_its_own_popup_or_the_page():
    assert [ret(at("AXRow", "hardwell live")), ret(at("AXWebArea", "YouTube", y=0, x=0, w=400, h=300)), ret(at("AXRow", "x", y=150))] == ["allow"] * 3


def test_a_search_return_still_asks_anywhere_else_the_cursor_can_be():
    page, box = at("AXWebArea", "Page", y=0, x=0, w=400, h=300), lambda name, role="AXTextArea": {**BOX, "role": role, "title": name}
    asks = [ret(at("AXTextField", "To")), ret(at("AXRow", "Send")), ret(at("AXRow", "x", y=250)), ret(at("AXRow", "x", x=300, w=90)), ret(at("AXButton", "Search")), ret(at("AXWebArea", "Chat", x=250, y=200, w=140)),
            ret(page, field=box("Message Claude"), app="Claude"), ret(page, field=box("Add a comment")),
            ret(at("AXRow", "javascript:alert(1)"), field=box("Address and search bar", "AXComboBox"), typed='type #1 "javascript:alert(1)"')]
    assert asks == ["confirm"] * len(asks)


def test_a_no_leaves_one_event_with_the_verb_the_reason_and_how_long_it_stood_never_the_words(tmp_path):
    async def run():
        async with client("background") as (ws, s):
            s.telemetry = t = tele(tmp_path)
            for line in (DELETE, 'type "my secret plan\\n"'):
                work = asyncio.create_task(s.call("act", lines=[line]))
                q = await until(ws, "confirm.request")
                await asyncio.sleep(0.05)
                await send(ws, "confirm.reply", confirm_id=q["confirm_id"], approved=False)
                await work
            t.close()
            return t.path

    events = [e for e in read_run(asyncio.run(run())) if e["type"] == "answered_no"]
    assert [e["verb"] for e in events] == ["press", "type"] and all(e["reason"] and e["stood_s"] >= 0.05 and "secret" not in str(e) for e in events)


def test_type_by_name_reaches_only_what_takes_text():
    store, bound = ElementStore(), lambda n: asyncio.run(bind(n, store, timeout_s=0))
    store.put(table(el(4, "AXButton", "Search"), el(5, "AXRow", "Reply")))
    assert [bound(Named("type", n, r, "x")) for n, r in (("Search", None), ("Search", "button"), ("Reply", None))] == [None] * 3
    store.put(table(el(4, "AXButton", "Search"), el(6, "AXTextArea", "Search"), seq=2))
    assert bound(Named("type", "Search", text="x")) == 'type #6 "x"'
