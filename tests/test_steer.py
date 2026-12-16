"""Steering a running task: media keys beside it, a correction after a stop, typed requests, the step a takeover cut."""
import asyncio

from instant_client import running_brain, use_claude, wait_until
from test_listen import Spy, say

from freefall.config import Config
from freefall.server.session import Session


def test_turn_it_down_mid_task_keeps_the_task(monkeypatch):
    use_claude(monkeypatch, claude := Spy(delay_s=0.8))
    async def run():
        async with running_brain() as mac:
            await say(mac, "u1", "reply to Ana", final=True)
            await wait_until(lambda: claude.live == 1, what="Claude to be working")
            await say(mac, "u2", "turn it down", final=True)
            await wait_until(lambda: "press volumedown" in mac.lines(), what="the volume key")
            assert claude.live == 1 and claude.cancelled_at is None
    asyncio.run(run())


def test_no_the_other_one_joins_what_was_stopped_or_done_on_the_mac(monkeypatch):
    use_claude(monkeypatch, claude := Spy(delay_s=2.0))
    async def run():
        async with running_brain() as mac:  # stopped by the partial "no"
            await say(mac, "u1", "reply to Ana", final=True)
            await wait_until(lambda: claude.live == 1, what="Claude to be working")
            await say(mac, "u2", "no")
            await wait_until(lambda: claude.live == 0, what="the stop")
            await mac.frame()  # a stop asks for a fresh picture before the next task
            await say(mac, "u2", "no, the other one", final=True)
            await wait_until(lambda: len(claude.seen) == 2, what="the correction to reach Claude")
            assert "reply to Ana" in claude.seen[1] and "the other one" in claude.seen[1]
        async with running_brain() as mac:  # done on the Mac alone
            await say(mac, "u3", "click reply", final=True)
            await wait_until(lambda: len(mac.lines()) == 1, what="the click")
            await say(mac, "u4", "no, the other one", final=True)
            await wait_until(lambda: len(claude.seen) == 3, what="the correction to reach Claude")
            assert "click reply" in claude.seen[2] and "the other one" in claude.seen[2]
    asyncio.run(run())


def test_a_typed_request_mid_task_replaces_it(monkeypatch):
    use_claude(monkeypatch, claude := Spy(delay_s=2.0))
    async def run():
        async with running_brain() as mac:
            await say(mac, "u1", "reply to Ana", final=True)
            await wait_until(lambda: claude.live == 1, what="Claude to be working")
            await mac.send("input.text.append", text="summarize the other thread for Bob")
            await wait_until(lambda: len(claude.seen) == 2, what="the typed request to reach Claude")
            assert claude.cancelled_at is not None and "for Bob" in claude.seen[1]
        async with running_brain() as mac:  # a Mac-only run waits for its answer: the typed request still replaces it
            real, held = mac.send, []

            async def send(kind, **data):
                return held.append(data) or 0.0 if kind == "computer.command.results" and not held else await real(kind, **data)

            mac.send = send
            await say(mac, "u2", "click reply", final=True)
            await wait_until(lambda: held, what="the click to be on its way")
            await mac.send("input.text.append", text="summarize the other thread for Bob")
            await wait_until(lambda: len(claude.seen) == 3, what="the typed request to reach Claude")
    asyncio.run(run())


def test_typed_yes_approves_nothing_and_typed_no_answers_no():
    async def run():
        s, answers = Session(Config()), []
        s.resolve = lambda key, value: answers.append(value) or s.asking.discard(key)
        s.status, s.asking = "Waiting for you", {"q"}
        for text in ("yes", "no"):
            await s.ears.typed(text)
            await asyncio.gather(*s.ears.finals)
            answers.append(text)
        assert answers == ["yes", False, "no"]
    asyncio.run(run())


def test_claude_hears_which_step_a_new_request_cut(monkeypatch):
    use_claude(monkeypatch, claude := Spy(first='press #1\ndone "x"\n', answer='done "ok"\n', delay_s=0.05))
    async def run():
        async with running_brain() as mac:
            real, held = mac.send, []

            async def send(kind, **data):  # the Mac does not answer the first step: it is on its way
                return held.append(data) or 0.0 if kind == "computer.command.results" and not held else await real(kind, **data)

            mac.send = send
            await say(mac, "u1", "reply to Ana", final=True)
            await wait_until(lambda: held, what="the step to be on its way")
            await mac.send("input.text.append", text="summarize the other thread for Bob")
            await wait_until(lambda: len(claude.seen) == 2, what="the new request to reach Claude")
            assert "press #1" in claude.seen[1] and "cut off" in claude.seen[1]
    asyncio.run(run())
