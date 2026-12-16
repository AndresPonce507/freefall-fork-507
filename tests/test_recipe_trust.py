"""A shortcut he did not want is forgotten: an answer is not one, and a correction or a repeat on a still screen drops it."""

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from instant_client import running_brain, use_claude, wait_until
from test_listen import Spy, say

from freefall.recipes import Recipes
from freefall.server import listen, shortcuts

OPEN, ASK = ['open "Notes"'], "go to my favourite place"


def test_a_job_that_ended_in_an_answer_is_not_learned(tmp_path):
    s = SimpleNamespace(recipes=(recipes := Recipes(tmp_path / "recipes.json")), front="Safari", mode="live", cfg=SimpleNamespace(provider="claude-plan:x"), ears=SimpleNamespace(), clock=SimpleNamespace(now=lambda: 0.0))
    for text, said in (("who won the game", ["The Bills won."]), ("go to notes", [])):
        listen.remember(s, text, [], SimpleNamespace(steps=OPEN, cfg=SimpleNamespace(guide=False), said=said))
    assert (recipes.find("who won the game", "Safari"), recipes.find("go to notes", "Safari")) == (None, tuple(OPEN))


def after_shortcut(monkeypatch, then):  # ASK runs from its shortcut, then he says `then`: is it still remembered?
    use_claude(monkeypatch, claude := Spy(answer='done "ok"\n', delay_s=0.05))
    async def run():
        async with running_brain() as mac:
            recipes = Recipes(Path.home() / ".freefall" / "recipes.json")
            recipes.learn(ASK, "Mail", OPEN)
            start = mac.mark()
            await say(mac, "u1", ASK, final=True)
            await mac.wait_for("computer.commands", since=start, what="the shortcut to run")
            await asyncio.sleep(0.3)
            await say(mac, "u2", then, final=True)
            await wait_until(lambda: claude.seen, what="Claude asked after the second request")
            return recipes.find(ASK, "Mail")
    return asyncio.run(run())


@pytest.mark.parametrize("then", ["no, the other one", ASK])  # a correction, or the same words again on a still screen
def test_a_doubt_after_a_shortcut_forgets_it_and_goes_to_claude(monkeypatch, then):
    assert after_shortcut(monkeypatch, then) is None


def test_a_stop_meant_for_a_later_request_keeps_a_good_shortcut():
    gone = []
    ears = SimpleNamespace(shortcut=("open my mail", "Mail", 0.0, None), s=SimpleNamespace(clock=SimpleNamespace(now=lambda: 20.0), recipes=SimpleNamespace(forget=lambda *a: gone.append(a))))
    shortcuts.doubt(ears, "write an email to bob", False)  # a new request: only it could doubt the shortcut
    shortcuts.doubt(ears, "stop", True)
    assert gone == []
