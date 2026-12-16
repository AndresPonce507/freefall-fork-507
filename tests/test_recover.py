import asyncio

from test_server import DELETE, ack, client, frame, send, until

from freefall.providers.fake import FakeProvider


def play(monkeypatch, script, steps, mode="dry-run"):
    planner = FakeProvider(script=script)
    monkeypatch.setattr("freefall.server.session.get_provider", lambda *_: planner)

    async def run():
        async with client(mode) as (ws, s):
            s.cfg.provider = "claude-plan"  # not scripted, so it may act in background
            await send(ws, "input.text.append", text="test")
            await steps(ws, (await until(ws, "computer.commands"))["cmds"][0])
    asyncio.run(run())
    return planner.calls


async def fail(ws, c):
    await send(ws, "computer.command.results", results=[{"cmd_id": c["cmd_id"], "at": 1, "ok": False, "error": "x"}])


def test_a_failed_step_gets_a_new_turn_told_the_real_reason(monkeypatch):
    async def steps(ws, c):
        await ws.send(frame(18, "red"))
        await ack(ws, c, False)  # stale_target; the rest of that turn never runs
        assert (await until(ws, "computer.commands"))["cmds"][0]["line"] == 'done "ok"'
    seen = play(monkeypatch, ["click 2 3\npress space\n", 'done "ok"'], steps)[1]["messages"][1].content
    assert "The screen changed before that click; it did not run." in seen and "The user interrupted" not in seen


def test_third_failure_in_a_row_ends_the_task(monkeypatch):
    async def steps(ws, c):
        await fail(ws, c)
        for _ in range(2):
            await fail(ws, (await until(ws, "computer.commands"))["cmds"][0])
        await until(ws, "task.updated", state="stopped")
    assert len(play(monkeypatch, ["click 2 3\n"], steps)) == 3


def test_a_no_from_him_ends_the_task_even_after_a_failure(monkeypatch):
    async def steps(ws, c):
        await fail(ws, c)
        await send(ws, "confirm.reply", confirm_id=(await until(ws, "confirm.request"))["confirm_id"], approved=False)
        await until(ws, "task.updated", state="stopped")
    assert len(play(monkeypatch, ["press down\n", DELETE + "\n", 'done "ok"'], steps, "background")) == 2
