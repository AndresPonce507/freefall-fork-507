"""Room talk the Mac overhears: Claude answers `done "not for me"` and nothing is spoken, asked, kept or joined."""

import asyncio
import os
from pathlib import Path

from instant_client import StubClaude, running_brain, use_claude

from freefall import issues


async def hear(mac, text):
    """He says it; once the task is over, the mark and the last row sent for those words."""
    start = mac.mark()
    await mac.send("input.speech", utterance=f"u{start}", text=text, final=True, pointer={"x": 320, "y": 200})
    await mac.wait_for("computer.label.updated", since=start, where=lambda d: d["label"] == "Listening", what=f"{text!r} to end")
    rows = [e.data for e in mac.events[start:] if e.kind == "task.updated" and e.data["title"] == text]
    return start, rows[-1]


def kinds():
    return [r["kind"] for r in issues.load(Path(os.environ["HOME"]) / ".freefall" / "issues.jsonl")]


def test_talk_not_meant_for_the_mac_is_left_alone_without_a_word(monkeypatch):
    use_claude(monkeypatch, StubClaude('done "not for me"\n', delay_s=0.05))

    async def run():
        async with running_brain(log=True) as mac:
            quiet, row = await hear(mac, "So as we have already")
            assert row["state"] == "done" and row["notes"][-1] == "not for me", "the app drops a row that ends this way"
            await hear(mac, "So as we have already")  # the same words again at once: he is being ignored
            await hear(mac, "That's right you could be next")
            assert not [e for e in mac.events if e.kind in ("say", "error", "confirm.request")], "nothing spoken or asked"
            assert set(mac.lines()) == {'done "not for me"'}, "nothing done on the Mac"
            await mac.wait_for("computer.label.updated", since=quiet, where=lambda d: d.get("detail"), what="the sign")
            signs = [e.data for e in mac.events[quiet:] if e.kind == "computer.label.updated" and e.data.get("detail")]
            assert [s["detail"] for s in signs] == ["Not for me?"], "a word with something the Mac can do shows a sign; plain talk none"
            await asyncio.sleep(0.2)
            assert kinds() == ["ignored_him"], "a repeat is a problem of its own kind; one ignored is not"

    asyncio.run(run())


def test_an_unclear_request_still_gets_its_question(monkeypatch):
    use_claude(monkeypatch, StubClaude('say "What should I open?"\n', delay_s=0.05))

    async def run():
        async with running_brain(log=True) as mac:
            start, row = await hear(mac, "summarize this thread for Anna")
            said = await mac.wait_for("say", since=start, what="the question")
            assert said.data["text"] == "What should I open?" and row["notes"][-1] == "What should I open?"
            await asyncio.sleep(0.2)
            assert kinds() == ["asked_back"]

    asyncio.run(run())


def test_both_prompts_send_scraps_and_room_talk_to_not_for_me_not_to_a_question():
    """Real use 2, 190.3 and 249.8: "How much" and a long sentence that asked for nothing were each answered with a spoken question."""
    from freefall.brain.prompt import system_prompt

    for prompt in (system_prompt(), system_prompt(named=True)):
        rule = next(line for line in prompt.splitlines() if "not for me" in line)
        assert '"how much"' in rule and "asks you for nothing" in rule, rule
        assert "if unsure" not in rule, "unsure words are not a reason to ask out loud"
