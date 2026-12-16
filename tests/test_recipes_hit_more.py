"""A task he asks often runs with no Claude, said any way, and what it learned can be listed and deleted."""

import asyncio
import json
from pathlib import Path

from instant_client import running_brain, use_claude, wait_until
from test_listen import QUIET_FOR, Spy, say

from freefall.cli import main
from freefall.recipes import Recipes

ASK = "go to my favourite place"


def test_fillers_do_not_change_which_task_it_is(tmp_path):
    path = tmp_path / "recipes.json"
    path.write_text(json.dumps([{"app": "mail", "text": "um open the inbox", "lines": ['open "Mail"']}]))  # learned before, fillers and all
    recipes = Recipes(path)
    assert recipes.find("Okay, can you open the inbox please", "Mail") == ('open "Mail"',)
    recipes.learn("hey open the inbox", "Mail", ['open "Inbox"'])
    assert [e["text"] for e in json.loads(path.read_text())] == ["open the inbox"]  # one task, not two


def test_a_remembered_request_does_not_ask_claude_while_he_talks(monkeypatch):
    use_claude(monkeypatch, claude := Spy(answer='done "ok"\n', delay_s=0.05))

    async def run():
        async with running_brain() as mac:
            Recipes(Path.home() / ".freefall" / "recipes.json").learn(ASK, "Mail", ['open "Notes"'])
            await say(mac, "u1", ASK)
            await asyncio.sleep(QUIET_FOR)
            assert not claude.seen
            await say(mac, "u2", "go to my other place")  # not remembered: Claude starts on the words
            await wait_until(lambda: claude.seen, what="Claude asked on words it has not learned")

    asyncio.run(run())


def test_a_request_whose_first_part_ran_on_the_mac_is_learned_whole_and_replayed_without_claude(monkeypatch):
    use_claude(monkeypatch, claude := Spy(answer='press cmd+n\ndone "ok"\n', delay_s=0.05))
    words = f"open Notes then {ASK}"

    async def said_once(mac, uid):
        start = mac.mark()
        await say(mac, uid, words)
        await wait_until(lambda: mac.lines(start), what="the first clause on the Mac")
        await say(mac, uid, words, final=True)
        await wait_until(lambda: any(line.startswith("press") for line in mac.lines(start)), what="the second step")
        await asyncio.sleep(QUIET_FOR)
        return mac.lines(start)

    async def run():
        async with running_brain() as mac:
            assert await said_once(mac, "u1") == ['open "Notes"', "press cmd+n"]
            await wait_until(lambda: Recipes(Path.home() / ".freefall" / "recipes.json").find(words, "Mail"), what="the request learned whole under the app he began in")
            asked = len(claude.seen)
            assert await said_once(mac, "u2") == ['open "Notes"', "press cmd+n"]
            assert len(claude.seen) == asked  # the second time Claude was not asked

    asyncio.run(run())


def test_memory_lists_what_it_learned_and_deletes_one(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path))
    recipes = Recipes(tmp_path / ".freefall" / "recipes.json")
    recipes.learn("open the inbox", "Mail", ['open "Mail"'])
    recipes.learn("new note", "Notes", ["press cmd+n"])
    assert main(["memory"]) == 0
    out = capsys.readouterr().out
    assert "open the inbox" in out and "new note" in out
    assert main(["memory", "delete", "Open the inbox"]) == 0
    assert (recipes.find("open the inbox", "Mail"), recipes.find("new note", "Notes")) == (None, ("press cmd+n",))


def test_a_typed_request_with_the_same_words_is_learned_under_the_app_it_ran_in(tmp_path):
    from types import SimpleNamespace

    from freefall.server import listen

    voice, typed = SimpleNamespace(), SimpleNamespace(steps=["press cmd+n"], cfg=SimpleNamespace(guide=False), said=[])
    recipes = Recipes(tmp_path / "recipes.json")
    s = SimpleNamespace(recipes=recipes, front="Notes", mode="live", cfg=SimpleNamespace(provider="claude-plan:x"), clock=SimpleNamespace(now=lambda: 0.0),
                        ears=SimpleNamespace(began=("new note", "new note", "Mail", (), voice)))  # a voice request in Mail that never finished
    listen.remember(s, "new note", (), typed)
    assert (recipes.find("new note", "Mail"), recipes.find("new note", "Notes")) == (None, ("press cmd+n",))
