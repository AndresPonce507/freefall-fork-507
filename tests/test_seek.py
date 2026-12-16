"""find "text" and wait for "text": the app looks on its own, Claude is not asked in between."""
import asyncio
import time

from test_named_steps import H, Sink, W, el, make, tbl

from freefall.brain import seek
from freefall.commands import parse_line
from freefall.types import Frame


class Scrolls(Sink):
    """Each scroll that reaches the client shows the next list (a made-up one once they run out)."""

    def __init__(self, store, *lists):
        super().__init__()
        self.store, self.lists = store, list(lists)

    async def execute(self, cmd, frame):
        if cmd.verb == "scroll":
            self.store.put(self.lists.pop(0) if self.lists else rows(f"Row {len(self.cmds)}", table=f"more{len(self.cmds)}"))
        return await super().execute(cmd, frame)


def rows(*names, table="t"):
    return tbl(*(el(i + 1, n, role="AXRow") for i, n in enumerate(names)), table=table)


def test_find_scrolls_until_the_name_shows_without_asking_claude():
    brain, _, store = make('find "Ana"\npress "Ana"\ndone\n', rows("Bob", "Cy"))
    brain.executor = sink = Scrolls(store, rows("Dee", "Eve", table="t2"), rows("Fay", "Ana Lopez, last week", table="t3"))
    brain.killswitch = sink.killswitch
    asyncio.run(brain.run("open the email from Ana"))
    assert sink.seen == ["scroll 200 150 0 300", "scroll 200 150 0 300", "press #2"]
    assert len(brain.provider.calls) == 1  # one plan; nobody was asked between the scrolls


def test_a_name_that_never_shows_ends_at_the_time_limit_and_claude_is_told(monkeypatch):
    monkeypatch.setattr(seek, "FIND_S", 0.3)
    brain, _, store = make(['find "Nowhere"\npress "Nowhere"\n', "done\n"], rows("Bob"))
    brain.executor = sink = Scrolls(store)
    brain.killswitch = sink.killswitch
    t0 = time.monotonic()
    asyncio.run(brain.run("find it"))
    assert 0.3 <= time.monotonic() - t0 < 0.6 and set(sink.seen) == {"scroll 200 150 0 300"}  # no press after a miss
    told = brain.provider.calls[1]["messages"][1].content
    assert 'find "Nowhere" did not find it' in told and 'find "Nowhere" (not found)' in told


def test_a_miss_on_a_list_that_stops_changing_gives_up_after_three_scrolls():
    brain, sink, _ = make(['find "Nowhere"\npress "Nowhere"\n', "done\n"], rows("Bob"))
    asyncio.run(brain.run("find it"))
    assert [c for c in sink.seen if c.startswith("scroll")] == ["scroll 200 150 0 300"] * 3  # not 8 s of scrolls
    assert 'find "Nowhere" (not found)' in brain.confirmed


def test_wait_for_ends_when_the_name_shows_stops_at_its_cap_and_a_stop_ends_it_at_once(monkeypatch):
    assert parse_line('wait for "Done" 500').args == parse_line('wait for "Done"').args == {"text": "Done", "seconds": 60}

    async def go():
        brain, sink, store = make('wait for "download complete"\npress "Open"\ndone\n', rows("Bob"))
        asyncio.get_running_loop().call_later(0.2, store.put, rows("Download complete", "Open", table="t2"))
        t0 = time.monotonic()
        await brain.run("attach the invoice")
        assert time.monotonic() - t0 >= 0.2 and sink.seen == ["press #2"]  # it only looked: no scroll
        monkeypatch.setattr(seek, "MAX_WAIT_S", 0.3)
        brain, sink, store = make(['wait for "Never" 60\n', "done\n"], rows("Bob"))
        t0 = time.monotonic()
        await brain.run("x")
        assert 0.3 <= time.monotonic() - t0 < 0.6 and not sink.seen
        assert 'wait for "Never" 60 gave up' in brain.provider.calls[1]["messages"][1].content
        monkeypatch.setattr(seek, "MAX_WAIT_S", 60)
        brain, sink, store = make('wait for "Never"\n', rows("Bob"))
        stopped = []
        asyncio.get_running_loop().call_later(0.2, lambda: (stopped.append(time.monotonic()), brain.killswitch.trigger("stop")))
        assert (await brain.run("x")).status == "stopped" and time.monotonic() - stopped[0] < 0.1

    asyncio.run(go())


class Moving(Scrolls):
    """Each scroll moves the screen: a new frame lands, as on the real client."""

    def __init__(self, ring, store, *lists):
        super().__init__(store, *lists)
        self.ring, self.old = ring, []

    async def execute(self, cmd, frame):
        if cmd.verb == "scroll":
            self.old.append(frame is not self.ring.newest())
            self.ring.push(Frame(b"j", W, H, 0.0), seq=len(self.cmds) + 2)
        return await super().execute(cmd, frame)


def test_each_find_scroll_is_sent_on_the_newest_frame():
    brain, _, store = make('find "Ana"\npress "Ana"\ndone\n', rows("Bob"))
    brain.executor = sink = Moving(brain.ring, store, rows("Dee", table="t2"), rows("Ana", table="t3"))
    brain.killswitch = sink.killswitch
    asyncio.run(brain.run("x"))
    assert sink.old == [False, False]  # the client refuses a scroll aimed at an older screen (stale_target)


def test_find_does_not_count_the_text_typed_into_the_focused_field(monkeypatch):
    monkeypatch.setattr(seek, "FIND_S", 0.3)
    brain, sink, _ = make('find "Ana"\n', tbl(el(1, "Search", role="AXSearchField", value="Ana", focused=True)))
    asyncio.run(brain.run("find the email from Ana"))
    assert 'find "Ana" (not found)' in brain.confirmed and "scroll 200 150 0 300" in sink.seen
    brain, _, _ = make('find "Ana"\n', tbl(el(1, "Body", role="AXTextArea", value="Dear Ana", focused=True)))
    asyncio.run(brain.run("find the email from Ana"))
    assert 'find "Ana" (found)' in brain.confirmed  # a focused text area is the page itself, not a typed query
    brain, _, _ = make('find "Ana"\n', tbl(el(1, "Search", role="AXSearchField", placeholder="Ana", focused=True)))
    asyncio.run(brain.run("find the email from Ana"))
    assert 'find "Ana" (found)' in brain.confirmed
