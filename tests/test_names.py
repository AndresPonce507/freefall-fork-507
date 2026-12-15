"""Names: a spoken name binds to one enabled element on the table, or to nothing."""

import asyncio

from freefall.brain.names import bind, named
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
