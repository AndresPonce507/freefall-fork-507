"""The finish line for R1: what "it feels instant" means, on the real brain.

Each test starts `freefall.server.serve`, plays the Mac with `tests/instant_client.py` and puts a Claude
stub with a set delay behind it. Times run on one clock, from the moment the client sends to the moment
it receives. Order is checked before time, so a slow machine fails on what happened, not on a stopwatch.
"""

import asyncio
import time

from instant_client import (
    REPLY,
    REPLY_ALL,
    SEND,
    StubClaude,
    running_brain,
    use_claude,
    wait_until,
)

SOON = 0.100  # the most a person can wait and still feel it was instant
WORDS = "summarize this thread for Anna"  # no button, menu item or instant command fits it
CMD_T = 'press cmd+t\ndone "ok"\n'


def test_scroll_down_runs_from_a_partial_before_the_sentence_is_final(monkeypatch):
    claude = StubClaude()
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            start = mac.mark()
            await mac.speech("scroll down")  # `final` is never sent in this test
            what = 'a scroll from the partial "scroll down" (final not sent)'
            line = (await mac.wait_for("computer.commands", since=start, what=what)).data["cmds"][0]["line"]
            assert line.split()[0] == "scroll", f'"scroll down" as a partial ran {line!r}, not a scroll'
            await mac.speech("scroll down", final=True)
            for _ in range(60):  # up to 3 s on a busy Mac
                if sum(int(x.split()[-1]) for x in mac.lines(start)) >= 960:
                    break
                await asyncio.sleep(0.05)
            ways = [int(x.split()[-1]) for x in mac.lines(start)]
            assert sum(ways) == 960, f"the whole way is one scroll, a notch from the partial and the rest after: {ways}"

    asyncio.run(run())


def test_click_reply_presses_the_right_element_and_claude_is_never_asked(monkeypatch):
    claude = StubClaude(answer=f'press #{REPLY_ALL}\ndone "wrong"\n')
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            start = mac.mark()
            await mac.speech("click reply")
            await asyncio.sleep(0.3)  # he may still say "all"
            assert mac.lines(start) == [], f"pressed {mac.lines(start)} before the final text"
            await mac.speech("click reply", final=True)
            ran = await mac.wait_for("computer.commands", since=start, what='a press for "click reply"')
            assert not claude.asks, f"Claude was asked {len(claude.asks)} time(s) for a button on screen"
            sent = ran.data["cmds"][0]
            assert sent["line"] == f"press #{REPLY}", f'"click reply" ran {sent["line"]!r}, not press #{REPLY}'
            assert sent["element"] == {"table": "t1", "n": REPLY}
            await asyncio.sleep(0.3)
            assert mac.lines(start) == [f"press #{REPLY}"] and not claude.asks, f"ran {mac.lines(start)}, asked {len(claude.asks)}"

    asyncio.run(run())


def test_the_first_command_comes_within_100_ms_of_the_final_text(monkeypatch):
    claude = StubClaude(answer=CMD_T, delay_s=0.9, first='press cmd+w\ndone "wrong"\n')
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            start = mac.mark()
            await mac.speech("summarize this thread for Bob")  # words he takes back
            await asyncio.sleep(0.4)
            began = await mac.speech(WORDS)
            await asyncio.sleep(max(0.0, began + 1.0 - time.perf_counter()))
            said = await mac.speech(WORDS, final=True)  # the same words, 1 s later
            # Order first: Claude was asked from the partials only, once per set of words, never after the final text.
            assert len(claude.asks) == 2 and all(t < said for t in claude.asks), (
                f"Claude should be asked once per set of words, before the final text; asked {len(claude.asks)}"
            )
            ran = await mac.wait_for("computer.commands", since=start, what="the first command after the final text")
            assert ran.t >= said, "ran a command before the final text from a single answer"
            late = ran.t - max(said, claude.answered_at or said)  # a slow machine may answer after the final text
            assert late <= SOON, f"the first command came {late * 1000:.0f} ms after it could, wanted {SOON * 1000:.0f}"
            await asyncio.sleep(0.3)
            assert mac.lines(start) == ["press cmd+t"], f"ran {mac.lines(start)}, wanted only the answer for his last words"
            assert len(claude.asks) == 2, "asked Claude again after the final text"

    asyncio.run(run())


def test_turning_it_off_stops_everything_within_100_ms(monkeypatch):
    claude = StubClaude(answer=CMD_T, delay_s=0.9)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            start = mac.mark()
            await mac.speech(WORDS)
            await wait_until(lambda: claude.asks, what="Claude to be asked from the partial, so there is something to stop")
            await asyncio.sleep(0.1)
            before_off = mac.mark()
            off = await mac.off()
            await wait_until(lambda: claude.cancelled_at is not None, what="the request to Claude to be cancelled")
            paused = await mac.wait_for(
                "computer.label.updated", since=before_off, what="the Paused label", where=lambda d: d["label"] == "Paused"
            )
            assert claude.live == 0
            assert claude.cancelled_at - off <= SOON, f"Claude was cancelled {(claude.cancelled_at - off) * 1000:.0f} ms after off"
            assert paused.t - off <= SOON, f"Paused came {(paused.t - off) * 1000:.0f} ms after off"
            # Nothing runs later, not even when Claude would have answered.
            await asyncio.sleep(max(0.0, claude.asks[0] + 1.2 - time.perf_counter()))
            assert mac.lines(start) == [] and claude.answered_at is None

    asyncio.run(run())


def test_send_it_never_runs_before_the_final_text_and_asks_first(monkeypatch):
    claude = StubClaude(answer=f'press #{SEND}\ndone "sent"\n', delay_s=0.2)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            start = mac.mark()
            await mac.speech("send it")
            await asyncio.sleep(0.5)  # longer than Claude takes to answer
            await mac.speech("send it to Anna")
            await asyncio.sleep(0.5)
            await mac.speech("send it to Anna now")  # a second early answer that agrees: press Send
            await asyncio.sleep(0.5)
            early = [e.kind for e in mac.events[start:] if e.kind in ("computer.commands", "confirm.request")]
            assert not early, f"sent {early} to the Mac before the final text"
            await mac.speech("send it to Anna now", final=True)
            first = await mac.wait_for(("confirm.request", "computer.commands"), since=start, what='a question before "send it" runs')
            assert first.kind == "confirm.request", f"ran {mac.lines(start)} without asking first"
            await asyncio.sleep(0.2)
            assert mac.lines(start) == [], f"ran {mac.lines(start)} before his yes"
            await mac.answer(first.data["confirm_id"], True)
            ran = await mac.wait_for("computer.commands", since=start, what="the Send press after he said yes")
            assert ran.data["cmds"][0]["line"] == f"press #{SEND}"

    asyncio.run(run())
