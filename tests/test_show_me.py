"""Saying "show me" points instead of clicking, on the real brain with Claude replaced by a stub (see test_listen.py)."""

import asyncio
import os
from pathlib import Path

from instant_client import SEND, running_brain, use_claude, wait_until
from test_listen import QUIET_FOR, Spy, play, say

from freefall.brain.prompt import GUIDE_PROMPT, system_prompt
from freefall.recipes import Recipes

SHOWING = 'point #2 "Reply All"\ncircle 120 50 20\npress #2\ndone "shown"\n'


def pointed(claude) -> list[bool]:
    return [GUIDE_PROMPT[:80] in seen for seen in claude.seen]


def test_show_me_points_and_never_clicks_and_the_next_request_clicks_again(monkeypatch):
    claude = Spy(answer=SHOWING, delay_s=0.05)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            start = mac.mark()
            await say(mac, "u1", "okay, can you show me how to reply to everyone", final=True)
            await wait_until(lambda: any(x.startswith("circle") for x in mac.lines(start)), what="the circle")
            await asyncio.sleep(QUIET_FOR)
            lines = mac.lines(start)
            assert pointed(claude) == [True] and any(x.startswith("point") for x in lines), lines
            assert not [x for x in lines if x.startswith("press")], lines
            start = mac.mark()
            await say(mac, "u2", "reply to everyone", final=True)
            await wait_until(lambda: any(x.startswith("press") for x in mac.lines(start)), what="the click")
            assert pointed(claude) == [True, False]

    asyncio.run(run())


def test_nothing_runs_early_while_he_says_show_me_how_to_scroll_down(monkeypatch):
    claude = Spy(answer="scroll 320 200 0 360\n", delay_s=0.05)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            start = mac.mark()
            await play(mac, "u1", [(0, "show me how to", False), (300, "show me how to scroll", False),
                                   (600, "show me how to scroll down", False)])
            await asyncio.sleep(1.0)
            assert claude.seen and mac.lines(start) == []
            await say(mac, "u1", "show me how to scroll down", final=True)
            await asyncio.sleep(1.0)
            assert not [x for x in mac.lines(start) if x.startswith("scroll")]

    asyncio.run(run())


def test_the_early_answer_for_show_me_words_was_asked_with_the_pointing_prompt_and_is_used(monkeypatch):
    claude = Spy(answer='point #2 "Reply All"\ndone "shown"\n', delay_s=0.05)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            start = mac.mark()
            await say(mac, "u1", "show me how to reply to everyone")
            await wait_until(lambda: claude.seen, what="the early ask")
            await say(mac, "u1", "show me how to reply to everyone", final=True)
            await wait_until(lambda: any(x.startswith("point") for x in mac.lines(start)), what="the point")
            assert pointed(claude) == [True] and len(claude.asks) == 1

    asyncio.run(run())


def test_a_remembered_task_does_not_run_for_show_me_and_nothing_is_learned(monkeypatch):
    claude = Spy(answer='press cmd+n\ndone "shown"\n', delay_s=0.05)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            recipes = Recipes(Path(os.environ["HOME"]) / ".freefall" / "recipes.json")
            recipes.learn("show me how to reply to everyone", "Mail", ["press cmd+n"])
            start = mac.mark()
            await say(mac, "u1", "show me how to reply to everyone", final=True)
            await wait_until(lambda: claude.seen, what="Claude to be asked")
            await asyncio.sleep(QUIET_FOR)
            assert not [x for x in mac.lines(start) if x.startswith("press")]
            await say(mac, "u2", "show me how to forward it", final=True)
            await wait_until(lambda: len(claude.seen) == 2, what="the second ask")
            await asyncio.sleep(QUIET_FOR)
            assert recipes.find("show me how to forward it", "Mail") is None

    asyncio.run(run())


def test_show_me_the_send_button_points_at_it_without_claude(monkeypatch):
    claude = Spy(delay_s=0.05)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            start = mac.mark()
            await say(mac, "u1", "show me where the send button is", final=True)
            await wait_until(lambda: mac.lines(start), what="the point")
            await asyncio.sleep(QUIET_FOR)
            assert mac.lines(start) == [f'point #{SEND} "Send"'] and not claude.seen

    asyncio.run(run())


def test_an_acting_request_said_while_a_show_me_still_runs_acts(monkeypatch):
    claude = Spy(answer=SHOWING, delay_s=1.2)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            await say(mac, "u1", "show me how to reply to everyone", final=True)
            await wait_until(lambda: claude.seen, what="the show-me ask")
            start = mac.mark()
            await say(mac, "u2", "write a reply that says thanks", final=True)
            await wait_until(lambda: len(claude.seen) >= 2, what="the second ask")
            await asyncio.sleep(1.5 + QUIET_FOR)
            assert pointed(claude)[-1] is False, claude.seen[-1][-300:]
            assert [x for x in mac.lines(start) if x.startswith("press")], mac.lines(start)

    asyncio.run(run())


def test_show_me_how_to_then_a_pause_then_add_a_contact_is_one_request_that_only_points(monkeypatch):
    claude = Spy(answer=SHOWING, delay_s=0.6)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            start = mac.mark()
            await say(mac, "u1", "show me how to", final=True)
            await wait_until(lambda: claude.seen, what="the first ask")
            await say(mac, "u2", "add a contact", final=True)
            await asyncio.sleep(1.5 + QUIET_FOR)
            assert set(pointed(claude)) == {True}, pointed(claude)
            assert not [x for x in mac.lines(start) if x.startswith("press")], mac.lines(start)

    asyncio.run(run())


def test_his_answer_to_a_question_a_show_me_asked_still_joins_it(monkeypatch):
    claude = Spy(answer="Which message do you mean?\n", delay_s=0.05)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            await say(mac, "u1", "show me how to reply", final=True)
            await wait_until(lambda: claude.seen, what="the first ask")
            await asyncio.sleep(QUIET_FOR)
            await say(mac, "u2", "the one from Anna", final=True)
            await wait_until(lambda: len(claude.seen) >= 2, what="the second ask")
            assert pointed(claude) == [True, True], claude.seen[-1][-400:]
            assert "show me how to reply" in claude.seen[-1]

    asyncio.run(run())


def test_turning_freefall_on_gets_a_process_ready_for_the_pointing_prompt(monkeypatch):
    claude = Spy(delay_s=0.05)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            claude.warmed.clear()
            await mac.menu()
            await wait_until(lambda: system_prompt(elements=True, guide=True) in claude.warmed, what="the pointing prompt warmed")

    asyncio.run(run())


def test_how_do_i_where_is_and_what_next_are_teaching_but_a_mention_is_not():
    from freefall.server.listen import show_only

    for said in ("how do I crop a photo", "okay, where is the export button", "well what next", "what do I do now"):
        assert show_only(said), said
    for said in ("type how do I crop a photo", "tell her what next", "show", "the show goes on"):
        assert not show_only(said), said


def test_how_do_i_points_and_what_next_goes_on_from_the_lesson_and_neither_clicks(monkeypatch):
    claude = Spy(answer='point #2 "Reply All"\ndone "Click Reply All"\n', delay_s=0.05)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            start = mac.mark()
            await say(mac, "u1", "how do I reply to everyone", final=True)
            await wait_until(lambda: any(x.startswith("point") for x in mac.lines(start)), what="the point")
            await asyncio.sleep(QUIET_FOR)
            await say(mac, "u2", "okay what next", final=True)
            await wait_until(lambda: len(claude.seen) == 2, what="the second ask")
            await asyncio.sleep(QUIET_FOR)
            assert pointed(claude) == [True, True] and "how do I reply to everyone" in claude.seen[1]
            assert not [x for x in mac.lines(start) if x.startswith("press")]

    asyncio.run(run())
