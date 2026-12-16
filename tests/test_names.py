"""Names: a spoken name binds to one enabled element on the table, or to nothing."""

import asyncio

from freefall.brain.names import bind, named
from freefall.commands import Rejected, parse_line, quote
from freefall.elements import ElementStore, parse_table


def el(n, role, name, **kw):
    return dict(n=n, role=role, title=name, x=10 * n, y=10 * n, w=60, h=20, **kw)


def table(*els, seq=1):
    return parse_table({"table": "t1", "frame_seq": seq, "frame": [800, 600], "elements": list(els)})


def test_binds_at_once_when_one_element_fits():
    store = ElementStore()
    store.put(table(el(3, "AXButton", "Reply"), el(12, "AXButton", "Send")))
    assert asyncio.run(bind(named('press button "Send"'), store, timeout_s=0)) == "press #12"


def test_waits_for_a_later_table():
    async def run():
        store = ElementStore()
        store.put(table(el(3, "AXButton", "Reply")))

        async def later():
            await asyncio.sleep(0.01)
            store.put(table(el(3, "AXButton", "Reply"), el(12, "AXButton", "Send"), seq=2))

        task = asyncio.create_task(later())
        line = await bind(named('press "Send"'), store, timeout_s=1)
        await task
        return line

    assert asyncio.run(run()) == "press #12"


def test_two_equal_names_give_none():
    store = ElementStore()
    store.put(table(el(3, "AXButton", "Send"), el(12, "AXButton", "Send")))
    assert asyncio.run(bind(named('press "Send"'), store, timeout_s=0)) is None


def test_timeout_gives_none():
    store = ElementStore()
    store.put(table(el(3, "AXButton", "Reply")))
    assert asyncio.run(bind(named('press "Send"'), store, timeout_s=0.05)) is None


def test_type_in_keeps_the_text_exactly():
    store = ElementStore()
    store.put(table(el(7, "AXTextField", "To")))
    line = asyncio.run(bind(named('type in "To" "  Hi \\"Jev\\"\\n "'), store, timeout_s=0))
    assert line == 'type #7 "  Hi \\"Jev\\"\\n "'


def test_disabled_exact_name_does_not_bind_a_longer_name():
    store = ElementStore()
    store.put(table(el(3, "AXButton", "Delete", enabled=False), el(12, "AXButton", "Delete All")))
    assert asyncio.run(bind(named('press "Delete"'), store, timeout_s=0)) is None


def test_static_text_with_the_same_name_is_not_a_candidate():
    store = ElementStore()
    store.put(table(el(3, "AXStaticText", "Reply"), el(12, "AXButton", "Reply")))
    assert asyncio.run(bind(named('press "Reply"'), store, timeout_s=0)) == "press #12"


def _pressed(name, *els):
    store = ElementStore()
    store.put(table(*els))
    return asyncio.run(bind(named('press ' + quote(name)), store, timeout_s=0))


def test_a_name_cut_as_the_list_shows_it_presses_its_element():
    head = 'Alex "Pretti" memorial LIVE US immigration agent charged with murder over killing in Minneapolis'
    link, shown = el(5, "AXLink", head + " (3)"), table(el(5, "AXLink", head)).lines()[0].split('"', 1)[1].rsplit('"', 1)[0].replace('\\"', '"')
    assert shown.endswith("…") and len(shown) <= 61  # the list marks the cut; it costs one character
    assert all(_pressed(w, link, el(6, "AXLink", "News")) == "press #5" for w in (shown, shown[:-1], f" {shown[:-1]} ", head[:60]))
    exact = "a" * 60
    assert _pressed(exact, el(7, "AXButton", exact)) == "press #7" and _pressed(exact[:-1], el(7, "AXButton", exact)) is None  # not cut: whole
    assert _pressed("Ana", el(8, "AXButton", "Anabel")) is None and _pressed("Ana…", el(8, "AXButton", "Ana…")) == "press #8"


def test_two_names_cut_alike_press_nothing():
    head = "Memorial LIVE: US immigration agent charged with murder over the killing of a nurse"
    twins = (el(5, "AXLink", head), el(6, "AXLink", head + " - video"))
    shown = head[:60].rstrip() + "…"
    assert _pressed(shown, *twins) is None and _pressed(head[:60], *twins) is None
    assert _pressed(shown, twins[0], el(9, "AXButton", shown)) is None  # reads the same: not told apart


def test_plain_spellings_bind_the_typographic_names_the_mac_shows():
    for said, shown in [("Dont Save...", "Don’t Save…"), ("Don't Save", "Don’t Save"), ("Next", "Next ›"), ("Wi-Fi", "Wi‑Fi")]:
        assert _pressed(said, el(4, "AXButton", shown), el(5, "AXButton", "Other")) == "press #4"
    assert _pressed("Next", el(4, "AXButton", "Next page")) is None  # a word after it is another name


def test_a_half_quoted_type_line_is_refused_not_typed():
    for line in ('type "hello" in "Subject"', 'type "cats" and press return', 'type in To "ana"', 'type "hi"in "Subject"'):
        assert isinstance(parse_line(line), Rejected), line
    assert parse_line('type into "To" "ana"').args["named"].text == "ana"  # `into` is `in`
    assert parse_line('type "He said "yes" today"').args["text"] == 'He said "yes" today'


def test_click_with_a_name_presses_that_name():
    for line in ('click "Reply"', 'click on "Reply"', 'press on "Reply"'):
        assert parse_line(line).args["named"] == named('press "Reply"'), line
    assert parse_line('rightclick "Reply"') is None  # a right click is not a press
    assert parse_line('click "cmd+q"').verb == "named"  # a click names an element, it never presses keys


def test_type_and_focus_take_the_field_and_press_takes_the_button_when_both_are_named():
    field, button = el(3, "AXSearchField", "Search"), el(4, "AXButton", "Search")
    for verb, line in (("type", 'type in "Search" "x"'), ("focus", 'focus "Search"')):
        store = ElementStore()
        store.put(table(button, field))
        assert asyncio.run(bind(named(line), store, timeout_s=0)).split()[1] == "#3", verb
    assert _pressed("Search", button, field) == "press #4"
