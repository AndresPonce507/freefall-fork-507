"""What his words do while a question waits, and a correction while a task runs."""
import asyncio

import pytest
from instant_client import running_brain, use_claude, wait_until
from test_listen import Spy, say

from freefall.config import Config
from freefall.server import ears, listen
from freefall.server.session import Session

SEND = "write hello team in the chat and send it"  # types, then asks about the Return that may send


def test_a_correction_goes_on_with_the_same_task(monkeypatch):
    monkeypatch.setattr(ears, "JOIN_S", 0.0)  # a correction is not held to the pause join
    claude = Spy(delay_s=2.0)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            for n, words in enumerate(("reply to Ana", "no, the other one", "I meant Chrome")):
                await say(mac, f"u{n}", words, final=True)
                await wait_until(lambda n=n: len(claude.seen) > n, what=f"an ask for {words!r}")
            assert "reply to Ana" in claude.seen[1] and "the other one" in claude.seen[1]
            assert "reply to Ana" in claude.seen[2] and "I meant Chrome" in claude.seen[2] and "the other one" not in claude.seen[2]  # two utterances at most: the last correction replaces the one before
    asyncio.run(run())


def test_a_correction_with_no_task_is_a_new_request():
    async def run():
        s = Session(Config())
        h, r = s.ears.h, listen.Request("show me how to reply", (), None, 0.0)
        s.claude_ask = r
        join = lambda words: s.ears._join(h, [words])
        s.job = asyncio.get_running_loop().create_future()  # running for a long time: a correction still goes on
        assert join("no, el otro") is r and join("reply to Bob") is None and join("no, open Safari") is None
        s.job.cancel()
        r.ended, r.status, h.t0 = 100.0, "error", 101.0  # it just failed: still goes on
        assert join("not that one") is r
        h.t0 = 200.0  # long ago: a new request
        assert join("not that one") is None
    asyncio.run(run())


def test_words_while_a_question_waits():
    s, calls = Session(Config()), []
    s.asking = {"a", "b"}  # two questions up: a spoken No answers both
    s.resolve = lambda key, value: calls.append(value)
    assert [s.ears._answer(t) for t in ("open Safari", "no, open Safari", "no, el otro", "not that one")] == ["open Safari", "open Safari", "el otro", "not that one"]
    assert calls == [False] * 8
    assert s.ears._answer("hold on a second") is None and calls == [False] * 10  # a don't, not a command for Claude
    calls.clear()  # a spoken yes, or words that are nothing, never approve and never answer
    assert [s.ears._answer(t) for t in ("yes", "sure, go ahead", "sí", "do it", "continue", "um")] == [None] * 6
    assert calls == []


@pytest.mark.parametrize("ask, said", [
    (SEND, [("no", False)]),  # the final comes 0.4 to 1 s later: the partial must already have answered
    (SEND, [("wait", False), ("wait wait", True)]),
    (SEND, [("hold on", True)]),
    (SEND, [("no lo mandes", True)]),
    ("press command delete", [("no", True)]),  # asked by the Mac itself: the final alone must not leave "Waiting for you" up
])
def test_any_dont_beats_the_countdown(monkeypatch, ask, said):
    use_claude(monkeypatch, Spy(answer='type "hello team\\n"\ndone "ok"\n', delay_s=0.05))

    async def run():
        async with running_brain() as mac:
            await mac.frame()
            await say(mac, "q", ask, final=True)
            q = await mac.wait_for("confirm.request", what="the question")
            for text, final in said:
                await say(mac, "w", text, final=final)
            await asyncio.sleep(0.3)
            await mac.answer(q.data["confirm_id"], True)  # the countdown's own yes, a moment later
            await asyncio.sleep(0.5)
            labels = [e.data["label"] for e in mac.events if e.kind == "computer.label.updated"]
            assert not mac.lines() and "Paused" not in labels and labels[-1] != "Waiting for you"
    asyncio.run(run())


def test_a_stop_cut_short_still_ends_the_task():
    async def run():
        s = Session(Config())
        s.job = asyncio.create_task(asyncio.Event().wait())  # the task, waiting on a countdown
        s.ears.drop = lambda: asyncio.Event().wait()  # the stop is cut short while it waits here
        stopping = asyncio.create_task(s.stop())
        await asyncio.sleep(0.05)
        stopping.cancel()
        await asyncio.gather(stopping, return_exceptions=True)
        assert s.job.done()
        s.idle()  # and the session is not left busy
    asyncio.run(run())


def test_f1_a_stop_word_said_twice_stops_the_running_task(monkeypatch):
    claude = Spy(delay_s=2.0)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            await mac.frame()
            await say(mac, "w", "summarize this thread for Anna", final=True)
            await wait_until(lambda: claude.live == 1, what="Claude to be asked")
            await say(mac, "s", "stop stop")  # a partial: only these words can stop it
            await asyncio.sleep(0.6)
            assert claude.live == 0
    asyncio.run(run())


def test_f2_a_stop_with_a_filler_or_a_polite_word_is_a_stop():
    assert all(listen.stop_words(t) in listen.STOP for t in ("eh para", "este para", "para por favor", "stop right now", "stop everything", "no ya"))
    stops = ("no stop", "no, stop", "wait stop", "stop wait", "no wait", "no para", "espera para", "never mind never mind", "never mind stop",
             "no no no stop", "hold on", "hang on", "no um stop", "no hold on", "stop, no")
    assert all(listen.stop_words(t) in listen.STOP for t in stops)
    assert not any(listen.stop_words(t) in listen.STOP for t in ("stop the video", "stop sharing", "no open safari", "wait for me", "stop, open Safari", "hold on a second"))
    answers_only = ("no", "no wait", "wait wait", "no, hold on", "espera")  # a waiting question: these only say No
    assert all(listen.stop_words(t) in listen.NO_WORDS for t in answers_only)
    assert not any(listen.stop_words(t) in listen.NO_WORDS for t in ("no stop", "no para", "never mind", "wait stop"))  # these end the task


def test_f3_just_show_me_only_points():
    assert all(map(listen.show_only, ("just show me where reply is", "well, show me the button", "eh show me this", "go ahead and show me", "can you just show me it")))
    assert not listen.show_only("type show me the money")


def test_f5_an_address_does_not_open_before_the_words_are_final():
    screen = listen.Screen(640, 400)
    assert listen.harmless("open Safari", screen) and not listen.harmless("open https://bloomberg.co", screen)
