"""A touch pauses a task, and "continue" and "try again" do what he means. The clock is handed in; nothing waits for real."""

import asyncio
import json

from instant_client import StubClaude, element, running_brain, use_claude, wait_until
from test_server import DELETE, ack, client, frame, send

from freefall.providers.fake import FakeProvider

PAUSED = "Paused while you use the Mac"
BACK = "He used the Mac himself for a moment; look again before the next step."
WAITS = "Paused. Say continue to go on."
NOTHING = {"go on": "There is nothing to continue.", "again": "There is nothing to try again."}

TASK = "open a tab and click"
WALK = "press cmd+t\nclick 2 3\n"  # the first step runs, the second is in flight when he touches the mouse


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


async def event(ws, kind, **fields):
    async with asyncio.timeout(3):
        while True:
            e = json.loads(await ws.recv())
            if e["type"] == kind and fields.items() <= e["data"].items():
                return e["data"]


async def until_true(test):
    async with asyncio.timeout(3):
        while not test():
            await asyncio.sleep(0.005)


def play(monkeypatch, script, steps, mode="dry-run"):
    planner = FakeProvider(script=script)
    monkeypatch.setattr("freefall.server.session.get_provider", lambda *_: planner)

    async def run():
        async with client(mode) as (ws, s):
            clock = s.resume.now = Clock()
            s.resume.sleep = lambda _: asyncio.sleep(0.001)
            s.cfg.provider = "claude-plan"  # not scripted, so it may act in background
            frames = asyncio.create_task(screen(ws))
            try:
                await steps(ws, s, clock, planner)
            finally:
                frames.cancel()

    asyncio.run(run())
    return planner.calls


async def start_walk(ws):
    await send(ws, "input.text.append", text=TASK)
    await ack(ws, (await event(ws, "computer.commands"))["cmds"][0])
    return (await event(ws, "computer.commands"))["cmds"][0]  # the click, in flight


async def nudge(ws, s, clock, step=0.0, scope="bump"):  # "bump": the mouse alone; "user-input": he took over
    clock.t += step
    await send(ws, "computer.input.nack", scope=scope, cmd_ids=[])
    await until_true(lambda: s.resume.pause and (s.resume.pause.over if scope == "user-input" else s.resume.pause.last == clock.t))


async def screen(ws):
    """The Mac keeps sending frames, so a task that waits for a fresh look gets one."""
    for seq in range(18, 10_000):
        await asyncio.sleep(0.02)
        await ws.send(frame(seq))


def test_a_bump_goes_on_by_itself_after_a_quiet_moment_in_the_same_app_and_a_click_or_a_key_never_does(monkeypatch):
    async def steps(ws, s, clock, planner):
        await start_walk(ws)
        for _ in range(3):  # three nudges in a row make one pause
            await nudge(ws, s, clock, 1.0)
        await event(ws, "computer.label.updated", label=PAUSED)
        await asyncio.sleep(0.05)
        assert len(planner.calls) == 1 and s.resume.pause  # still at it: nothing goes on
        clock.t += 1.6
        await until_true(lambda: not s.resume.pause)  # the look at the screen is no longer awaited: the newest picture is fresh enough
        assert (await event(ws, "computer.commands"))["cmds"][0]["line"] == 'done "ok"'

    calls = play(monkeypatch, [WALK, 'done "ok"'], steps)
    asked = calls[1]["messages"][1].content
    assert len(calls) == 2 and BACK in asked and "Already done before he took over" in asked and "press cmd+t" in asked
    assert "The step click 2 3 was cut off" in asked, "the step in flight may have happened: Claude is told so"

    async def took_over(ws, s, clock, planner):  # a click or a key: no timer, and a bump after it changes nothing
        await start_walk(ws)
        await nudge(ws, s, clock, 1.0, "user-input")
        await event(ws, "computer.label.updated", label=WAITS)
        await send(ws, "computer.input.nack", scope="bump", cmd_ids=[])
        clock.t += 100
        await asyncio.sleep(0.1)
        assert len(planner.calls) == 1 and s.resume.pause and s.resume.pause.over
        await send(ws, "input.speech", utterance="u1", text="continue", final=True, pointer={"x": 1, "y": 1})
        assert (await event(ws, "computer.commands"))["cmds"][0]["line"] == 'done "ok"'

    play(monkeypatch, [WALK, 'done "ok"'], took_over)

    async def elsewhere(ws, s, clock, planner):  # he went to another app to read: it does not pull him back
        s.front = "Mail"
        await start_walk(ws)
        await nudge(ws, s, clock, 1.0)
        s.front = "Slack"
        clock.t += 1.6
        await event(ws, "error", code="paused")
        assert s.resume.cut is not None and not s.resume.pause

    assert len(play(monkeypatch, [WALK, 'done "ok"'], elsewhere)) == 1

    async def talking(ws, s, clock, planner):  # his words are judged first, but not for ever
        await start_walk(ws)
        await nudge(ws, s, clock, 1.0)
        await send(ws, "input.speech", utterance="u2", text="continue", final=False, pointer={"x": 1, "y": 1})
        await until_true(lambda: s.resume.pause.talking)
        clock.t += 1.6
        await asyncio.sleep(0.05)
        assert s.resume.pause
        clock.t += 3
        await until_true(lambda: not s.resume.pause)

    play(monkeypatch, [WALK, 'done "ok"'], talking)

    async def waiting(ws, s, clock, planner):  # while he is asked for his yes, the mouse is how he answers
        await send(ws, "input.text.append", text="delete it")
        ask = await event(ws, "confirm.request")
        await send(ws, "computer.input.nack", scope="user-input", cmd_ids=[])
        await asyncio.sleep(0.05)
        assert s.resume.pause is None and s.status == "Waiting for you"
        await send(ws, "confirm.reply", confirm_id=ask["confirm_id"], approved=True)
        assert (await event(ws, "computer.commands"))["cmds"][0]["line"] == DELETE

    play(monkeypatch, [DELETE + "\n"], waiting, "background")


def test_after_twenty_seconds_of_his_own_work_the_task_ends_and_says_how_to_go_on(monkeypatch):
    async def steps(ws, s, clock, planner):
        await start_walk(ws)
        for _ in range(20):  # never still for 1.5 s
            await nudge(ws, s, clock, 1.0)
        clock.t += 1.0
        assert (await event(ws, "error", code="paused"))["message"] == WAITS
        assert s.resume.cut.ran == ("press cmd+t",)

    assert len(play(monkeypatch, [WALK], steps)) == 1


def test_escape_command_r_and_stop_still_end_everything_at_once_also_during_a_pause(monkeypatch):
    async def steps(ws, s, clock, planner):
        await start_walk(ws)  # running: Esc twice, or Command+R
        await send(ws, "computer.input.nack", scope="escape", cmd_ids=[])
        await event(ws, "computer.label.updated", label="Paused")
        await start_walk(ws)  # paused: one Esc
        await nudge(ws, s, clock)
        await send(ws, "computer.input.nack", scope="escape", cmd_ids=[])
        await event(ws, "computer.label.updated", label="Paused")
        assert s.resume.pause is None
        await start_walk(ws)  # paused: the word "stop"
        await nudge(ws, s, clock)
        await send(ws, "input.speech", utterance="u1", text="stop", final=True, pointer={"x": 1, "y": 1})
        await event(ws, "computer.label.updated", label="Paused")
        clock.t += 5
        await asyncio.sleep(0.1)
        assert s.resume.pause is None and s.current is None

    assert len(play(monkeypatch, [WALK], steps)) == 3


def test_continue_takes_up_the_last_unfinished_task_and_never_repeats_a_step_that_ran(monkeypatch):
    async def steps(ws, s, clock, planner):
        s.front = "Mail"
        await start_walk(ws)
        await send(ws, "computer.input.nack", scope="escape", cmd_ids=[])
        await event(ws, "computer.label.updated", label="Paused")
        s.front = "Finder"  # the app he was in has gone
        await send(ws, "input.speech", utterance="u1", text="Continue.", final=True, pointer={"x": 1, "y": 1})
        last = (await event(ws, "computer.commands"))["cmds"][0]
        assert last["line"] == 'done "ok"'
        await ack(ws, last)
        await until_true(lambda: s.current is None)
        await send(ws, "input.text.append", text="sigue")  # the task finished
        assert (await event(ws, "error", code="resume"))["message"] == NOTHING["go on"]
        s.last_scroll = (s.clock.now(), 0, 120)  # "keep going" after a scroll stays that scroll
        await send(ws, "input.text.append", text="keep going")
        assert (await event(ws, "computer.commands"))["cmds"][0]["line"].startswith("scroll")

    calls = play(monkeypatch, [WALK, 'done "ok"'], steps)
    asked = calls[1]["messages"][1].content
    assert len(calls) == 2 and TASK in asked and "go on with this task" in asked and "Already done" in asked and "Mail" in asked


def test_continue_after_ten_minutes_and_try_again_runs_the_last_request_from_the_start(monkeypatch):
    async def steps(ws, s, clock, planner):
        await send(ws, "input.text.append", text="try again")  # nothing was asked yet
        assert (await event(ws, "error", code="resume"))["message"] == NOTHING["again"]
        await start_walk(ws)
        await send(ws, "computer.input.nack", scope="escape", cmd_ids=[])
        await event(ws, "computer.label.updated", label="Paused")
        clock.t += 601
        await send(ws, "input.text.append", text="continue")
        assert (await event(ws, "error", code="resume"))["message"] == NOTHING["go on"]
        await send(ws, "input.text.append", text="Try again")
        assert (await event(ws, "computer.commands"))["cmds"][0]["line"] == "press cmd+t"

    calls = play(monkeypatch, [WALK], steps)
    assert len(calls) == 2 and TASK in calls[1]["messages"][1].content and "Already done" not in calls[1]["messages"][1].content


def test_continue_presses_a_continue_button_on_the_screen_before_it_takes_up_an_old_task(monkeypatch):
    """He stopped a Mail task on purpose; minutes later an installer shows Continue and he says "continue"."""
    claude = StubClaude(answer='done "ok"\n', delay_s=2.0)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            await mac.speech("summarize this thread for Anna", final=True)
            await wait_until(lambda: claude.asks, what="Claude to be asked")
            await mac.off()
            await mac.wait_for("computer.label.updated", what="Paused", where=lambda d: d["label"] == "Paused")
            await mac.table([element(1, "AXButton", 20, 40, title="Continue")], app="Installer", bundle="com.apple.installer")
            await asyncio.sleep(0.05)
            start = mac.mark()
            await mac.send("input.speech", utterance="u_2", text="continue", final=True, pointer={"x": 320, "y": 200})
            await asyncio.sleep(0.1)
            await mac.frame()
            await mac.wait_for(("computer.commands", "confirm.request"), since=start, what="an answer to continue")
            assert len(claude.asks) == 1, "the stopped Mail task was started again in another app"

    asyncio.run(run())
