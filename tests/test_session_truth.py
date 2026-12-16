"""The pill tells the truth, and one bug or a full disk never ends the session."""
import asyncio
import errno
from types import SimpleNamespace

from test_server import client, send, until

from freefall.server import handlers
from freefall.telemetry import Telemetry


def test_a_second_request_sends_no_old_row_and_a_stop_ends_on_paused():
    async def run():
        async with client() as (_ws, s):
            seen = []
            s.emit = lambda kind, **d: asyncio.sleep(0, seen.append((kind, d)))
            one = s.tasks.add("one")
            s.tasks.done(one.id)
            await s.publish_tasks()
            two = s.tasks.add("two", activate=True)
            await s.publish_tasks()
            assert [d["task_id"] for _, d in seen] == [one.id, two.id]  # one is told once
            s.current = two.id
            await s.stop()
            after = [(k, d.get("label") or d.get("state")) for k, d in seen[2:]]
            assert after[0] == ("computer.label.updated", "Paused") and ("task.updated", "done") not in after

    asyncio.run(run())


def test_a_bug_in_one_event_costs_one_sentence_not_the_session(monkeypatch):
    async def run():
        async with client() as (ws, s):
            s.job = job = asyncio.create_task(asyncio.sleep(30))  # a task still acting
            monkeypatch.setitem(handlers.HANDLERS, "client.state", lambda *_: (_ for _ in ()).throw(IndexError))
            await send(ws, "client.state")
            assert "did not expect" in (await until(ws, "error", code="task"))["message"]
            await asyncio.sleep(0)
            assert job.cancelled()  # a bug never leaves a task acting unwatched
            monkeypatch.undo()
            await send(ws, "input.text.append", text="next step")
            await until(ws, "computer.commands")

    asyncio.run(run())


def test_a_full_disk_loses_log_lines_not_the_task(tmp_path):
    t = Telemetry(tmp_path / "runs", SimpleNamespace(now=lambda: 1.0), session_id="s_1", issues=tmp_path / "i.jsonl")
    t._fh.write = lambda _: (_ for _ in ()).throw(OSError(errno.ENOSPC, "full"))
    t.event("task_start", task_id="t1")
    t.event("task_failed", error="x")
    assert t._fh is None
