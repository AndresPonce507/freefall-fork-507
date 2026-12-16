"""After a step that loads a page, an empty list is waited for before Claude is asked."""
import asyncio
import json
import time

from test_issues import listed, tele
from test_named_steps import H, W, el, make, tbl

from freefall.brain import settle
from freefall.elements import parse_table
from freefall.providers.fake import FakeProvider
from freefall.types import Frame


class Timed(FakeProvider):
    def __init__(self, script):
        super().__init__(script=script)
        self.at = []

    async def stream(self, *a, **kw):
        self.at.append(time.monotonic())
        async for chunk in super().stream(*a, **kw):
            yield chunk


def links(n=12, seq=2):
    return tbl(*[el(i, f"Link {i}") for i in range(1, n + 1)], table="t2", seq=seq)


def test_an_empty_list_after_opening_a_page_waits_for_the_page_before_asking():
    async def go():
        provider = Timed(['open "https://example.com"\n', "done\n"])
        brain, _, store = make(None, tbl(), provider=provider)
        asyncio.get_running_loop().call_later(0.5, store.put, links())
        await brain.run("open it")
        assert provider.at[1] - provider.at[0] >= 0.5 and provider.at[1] - provider.at[0] < 1.2
        assert len(provider.calls) == 2 and "Link 12" in provider.calls[1]["messages"][1].content
        # The same answer that opens and says done ends as before: no wait.
        provider = Timed(['open "https://example.com"\ndone\n'])
        brain, _, _ = make(None, tbl(), provider=provider)
        t0 = time.monotonic()
        await brain.run("open it")
        assert len(provider.calls) == 1 and time.monotonic() - t0 < 0.5

    asyncio.run(go())


def test_a_page_that_never_lists_anything_is_asked_about_after_the_limit(monkeypatch):
    monkeypatch.setattr(settle, "LIMIT_S", 0.6)

    async def go():
        provider = Timed(['open "https://a.example"\n', 'open "https://b.example"\n', "done\n"])
        brain, _, _ = make(None, tbl(), provider=provider, max_turns=3)
        await brain.run("open it")
        first, second = provider.at[1] - provider.at[0], provider.at[2] - provider.at[1]
        assert 0.6 <= first < 1.0  # once the whole limit, then Claude is asked anyway
        assert second < 0.3  # an app that listed nothing for the whole limit is not waited for again
        # A terminal lists nothing by nature: not waited for at all.
        brain, _, _ = make(None, tbl(), provider=(provider := Timed(['open "Ghostty"\n', "done\n"])))
        brain.frontmost_app = lambda: "Ghostty"
        await brain.run("open it")
        assert provider.at[1] - provider.at[0] < 0.3
        # A first turn with nothing just opened never waits either.
        brain, _, _ = make("done\n", tbl(), provider=Timed(["done\n"]))
        t0 = time.monotonic()
        await brain.run("what")
        assert time.monotonic() - t0 < 0.3

    asyncio.run(go())


def test_a_stop_ends_the_wait_at_once():
    async def go():
        provider = Timed(['open "https://example.com"\n', "done\n"])
        brain, _, _ = make(None, tbl(), provider=provider, max_turns=3)
        asyncio.get_running_loop().call_later(0.4, brain.killswitch.trigger, "stop")
        t0 = time.monotonic()
        assert (await brain.run("open it")).status == "stopped" and time.monotonic() - t0 < 1.0 and len(provider.calls) == 1
        # His mouse ends it too: the next turn starts right away.
        provider = Timed(['open "https://example.com"\n', "done\n"])
        brain, _, _ = make(None, tbl(), provider=provider, max_turns=3, verify_done=False)
        asyncio.get_running_loop().call_later(0.4, brain.interrupt)
        await brain.run("open it")
        assert provider.at[1] - provider.at[0] < 1.0

    asyncio.run(go())


def test_an_empty_list_says_why(tmp_path, capsys):
    why = {"windows": 2, "roots": 1, "read": 14, "off_display": 3, "covered": 1, "unnamed": 2, "seconds": 0.04}
    base = {"table": "t1", "frame_seq": 1, "frame": [400, 300], "elements": []}
    assert parse_table({**base, "nothing_listed": why}).nothing == "windows=2 roots=1 read=14 off_display=3 covered=1 unnamed=2 seconds=0.04"
    assert parse_table({**base, "nothing_listed": {**why, "roots": "Secret title", "read": -1}}).nothing == ""  # counts only
    t = tele(tmp_path)
    t.event("task_start", task_id="1", mode="background")
    t.event("turn", turn=1, context="Task: Open it\nFront app: Safari", elements=0, nothing="windows=2 roots=1 read=14")
    [p] = listed(capsys)
    assert p["kind"] == "nothing_listed" and "no elements were listed in Safari (windows=2 roots=1 read=14)" in json.dumps(p["why"])


def test_a_list_that_falls_to_a_few_after_a_press_waits_for_the_page_to_fill():
    # Recorded: 105 elements, a press, then 11 (the next page loading), then 114 three seconds later.
    def page(n, table, seq):
        return tbl(*[el(i, f"Link {i}", y=2 * i) for i in range(1, n + 1)], table=table, seq=seq)

    async def ask(before, during, press, paints=True):
        provider = Timed([f'press "Link {press}"\n', "done\n"])
        brain, sink, store = make(None, page(before, "t1", 1), provider=provider)
        sink.on_first = lambda: store.put(page(during, "t2", 2))
        loop = asyncio.get_running_loop()
        for i in range(1, 10 if paints else 0):  # a loading page keeps painting; a dialog is drawn once
            loop.call_later(0.05 * i, brain.ring.push, Frame(b"j", W, H, 10.0 + i))
        loop.call_later(0.5, store.put, page(60, "t3", 3))
        await brain.run("click it")
        return provider

    async def go():
        provider = await ask(105, 11, 22)
        assert provider.at[1] - provider.at[0] >= 0.5 and "Link 60" in provider.calls[1]["messages"][1].content
        provider = await ask(12, 4, 3)  # a short page that was short before is not a page loading
        assert provider.at[1] - provider.at[0] < 0.4
        provider = await ask(100, 12, 22, paints=False)  # a dialog opens over a big page: it is still, so Claude is asked at once
        assert provider.at[1] - provider.at[0] < 0.4

    asyncio.run(go())
