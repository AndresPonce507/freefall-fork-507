"""F2: words said while a question waits must not take the question away (real brain, stub Claude)."""

import asyncio

from instant_client import StubClaude, running_brain, use_claude, wait_until


async def say(mac, uid, text, final=False):
    return await mac.send("input.speech", utterance=uid, text=text, final=final, pointer={"x": 320, "y": 200})


def test_a_yes_said_while_a_question_waits_keeps_the_question_and_his_click_still_runs_it(monkeypatch):
    use_claude(monkeypatch, StubClaude(answer='type "hello team\\n"\ndone "ok"\n', delay_s=0.05))

    async def run():
        async with running_brain() as mac:
            start = mac.mark()
            await say(mac, "u1", "write hello team in the chat and send it", final=True)
            ask = await mac.wait_for("confirm.request", since=start, what="the question")
            await say(mac, "u2", "yes", final=True)  # he answers out loud; the mic is still on
            await asyncio.sleep(0.5)
            await mac.answer(ask.data["confirm_id"], True)
            await wait_until(lambda: any("hello team" in line for line in mac.lines(start)), what="the text typed after his yes")

    asyncio.run(run())


def test_stop_said_while_a_question_waits_still_ends_the_task(monkeypatch):
    use_claude(monkeypatch, StubClaude(answer='type "hello team\\n"\ndone "ok"\n', delay_s=0.05))

    async def run():
        async with running_brain() as mac:
            start = mac.mark()
            await say(mac, "u1", "write hello team in the chat and send it", final=True)
            ask = await mac.wait_for("confirm.request", since=start, what="the question")
            await say(mac, "u2", "stop", final=True)
            await mac.wait_for("computer.label.updated", since=start, where=lambda d: d["label"] == "Paused", what="the task ended")
            await mac.answer(ask.data["confirm_id"], True)
            await asyncio.sleep(0.5)
            assert not any("hello team" in line for line in mac.lines(start))

    asyncio.run(run())
