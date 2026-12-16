import asyncio

from test_outside_asks import rig
from test_server import DELETE, ack, client, send, until

from freefall.commands import parse_line
from freefall.safety.gate import SafetyGate
from freefall.safety.offline import Verdict
from freefall.server import dispatch

EMPTY_TRASH = "press cmd+shift+delete"


async def no_to(ws, work):
    q = await until(ws, "confirm.request")
    await send(ws, "confirm.reply", confirm_id=q["confirm_id"], approved=False)
    return q, await work


def countdown_ask(s):
    s.cmd_id = "c_1"
    return asyncio.create_task(dispatch.WireGate(s, None).ask(parse_line("press q"), Verdict("confirm", "send", auto=True)))


def test_auto_question_asks_with_four_seconds_and_auto():
    async def run():
        async with client("background") as (ws, s):
            s.current = s.tasks.add("delete it", activate=True).id
            q, done = await no_to(ws, asyncio.create_task(s.call("act", lines=[DELETE])))
            assert q["auto"] is True and q["countdown_s"] == 4 and "denied" in done[-1]
            q, _ = await no_to(ws, asyncio.create_task(s.call("act", lines=[EMPTY_TRASH])))  # still waits for his Yes
            assert "auto" not in q and q["countdown_s"] == 60
        gate = SafetyGate()
        for held in ({"shift"}, {"option"}):  # a held modifier turns Move to Trash into Empty Trash or Delete Immediately
            gate.held = held
            v = await gate.assess(parse_line("press cmd+delete", width=1000, height=800))
            assert v.action == "confirm" and v.auto is False, held

    asyncio.run(run())


def test_waiting_question_that_runs_out_tells_him(monkeypatch):
    for name in ("ASK_S", "AUTO_S", "AUTO_SLACK_S"):
        monkeypatch.setattr(dispatch, name, 0.2)

    async def run():
        async with client("background") as (ws, s):
            s.current = s.tasks.add("delete it", activate=True).id
            for line, why in ((EMPTY_TRASH, "didn't answer"), (DELETE, "never finished")):  # a countdown nobody answered too
                work = asyncio.create_task(s.call("act", lines=[line]))
                said = await until(ws, "say")
                assert "didn't do it" in said["text"] and why in said["text"]
                assert "denied" in (await work)[-1]

    asyncio.run(run())


def test_auto_is_refused_for_outside_programs():
    async def run():
        async with rig("background") as (ws, _s, ask):
            q, _ = await no_to(ws, ask(op="act", lines=[DELETE]))
            assert "auto" not in q and q["countdown_s"] == 60

    asyncio.run(run())


def test_a_send_he_never_asked_for_or_another_program_started_waits_for_his_yes():
    async def run():
        async with rig("dry-run") as (ws, s, ask):
            s.current = s.tasks.add("open the report", activate=True).id  # a Send planted on the page is not in his words
            q, _ = await no_to(ws, countdown_ask(s))
            assert "auto" not in q and q["countdown_s"] == 60
            s.current = s.tasks.add("send it to Ana", activate=True).id
            q, _ = await no_to(ws, countdown_ask(s))
            assert q["auto"] is True and q["countdown_s"] == 4
            work = ask(op="run_task", text="send it to Ana")
            await send(ws, "confirm.reply", confirm_id=(await until(ws, "confirm.request"))["confirm_id"], approved=True)
            s.current = (await work)["value"]["task_id"]  # the same words, in a task another program started
            await ack(ws, (await until(ws, "computer.commands"))["cmds"][0])
            q, _ = await no_to(ws, countdown_ask(s))
            assert "auto" not in q

    asyncio.run(run())
