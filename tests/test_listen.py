"""What runs while he is still talking, on the real brain (the finish line is in test_instant_feel.py).

Words go in as `input.speech`; what the Mac is told to do, and what Claude is asked, comes out.
"""

import asyncio
import json
import os
import re
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from instant_client import (
    MAIL_TABLE,
    SEND,
    StubClaude,
    element,
    running_brain,
    use_claude,
    wait_until,
)

from freefall.brain.prompt import system_prompt
from freefall.config import Config
from freefall.elements import parse_table
from freefall.providers.base import ProviderError
from freefall.recipes import Recipes
from freefall.server import ears, listen, problems
from freefall.server.listen import Screen, harmless

WORDS = "summarize this thread for Anna"
RISKY_ANSWER = f'press #{SEND}\ntype "hi"\npress return\ndone "x"\n'
QUIET_FOR = 0.45  # longer than a partial must stay unchanged, and than the gap between two requests


class Spy(StubClaude):
    """The stub, plus what it was told."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.seen: list[str] = []
        self.warmed: list[str] = []

    def warm(self, system: str) -> None:
        self.warmed.append(system)

    async def stream(self, messages=(), **kwargs):
        self.seen.append("\n".join(m.content for m in messages))
        async for chunk in super().stream():
            yield chunk


class Failing(StubClaude):
    async def stream(self, *_, **__):
        self.asks.append(time.perf_counter())
        raise ProviderError("Your Claude plan limit was reached. Try again later.")
        yield ""


async def say(mac, uid, text, final=False):
    return await mac.send("input.speech", utterance=uid, text=text, final=final, pointer={"x": 320, "y": 200})


def scrolls(mac, since=0):
    return [line.split()[-1] for line in mac.lines(since) if line.startswith("scroll")]


async def play(mac, uid, timed):
    """(ms after the first, text, final) as the real ear sent them (about a word every 240 ms)."""
    t0 = time.perf_counter()
    for ms, text, final in timed:
        await asyncio.sleep(max(0.0, t0 + ms / 1000 - time.perf_counter()))
        await say(mac, uid, text, final)


def answer_slowly_or_badly(mac, *, slow_open_s=0.0, no_app=None, slow_scroll_s=0.0):
    """The Mac answers an `open` once the app has a window (`slow_open_s`), or says there is no app `no_app`; a scroll after `slow_scroll_s`."""
    real = mac.send

    async def send(kind, **data):
        if kind == "computer.command.results":
            line = next(e for e in reversed(mac.events) if e.kind == "computer.commands").data["cmds"][0]["line"]
            await asyncio.sleep(slow_scroll_s if line.startswith("scroll ") else 0.0)
            if line.startswith("open "):
                await asyncio.sleep(slow_open_s)
                if line == f'open "{no_app}"':
                    data["results"] = [dict(r, ok=False, error="open_not_found: no such app") for r in data["results"]]
        return await real(kind, **data)

    mac.send = send


def test_a_step_that_ran_early_is_not_run_again_by_the_final_text(monkeypatch):
    claude = Spy(delay_s=0.05)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            start = mac.mark()
            await say(mac, "u1", "scroll down then scroll up")
            await wait_until(lambda: len(mac.lines(start)) == 1, what="the first clause to run from the partial")
            await asyncio.sleep(QUIET_FOR)
            assert scrolls(mac, start) == ["960"], "the last clause must wait for the final text"
            await say(mac, "u1", "scroll down then scroll up", final=True)
            await wait_until(lambda: len(mac.lines(start)) == 2, what="the last clause after the final text")
            await asyncio.sleep(QUIET_FOR)
            assert scrolls(mac, start) == ["960", "-960"] and not claude.asks

    asyncio.run(run())


def test_a_sentence_that_turns_around_never_runs_what_he_took_back(monkeypatch):
    claude = Spy(answer='done "ok"\n', delay_s=0.05)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            start = mac.mark()
            await say(mac, "u1", "open Mail")
            await wait_until(lambda: mac.lines(start), what="the harmless open from the partial")
            await say(mac, "u1", "open Mail, no, Notes", final=True)
            await wait_until(lambda: claude.seen, what="Claude to get the whole sentence")
            await asyncio.sleep(QUIET_FOR)
            assert [x for x in mac.lines(start) if x != 'done "ok"'] == ['open "Mail"'], "only the step he had said ran"
            assert "open Mail, no, Notes" in claude.seen[0] and 'open "Mail"' in claude.seen[0]
            assert len(claude.asks) == 1

    asyncio.run(run())


def test_words_that_already_ran_are_not_asked_again(monkeypatch):
    claude = Spy(answer='done "ok"\n', delay_s=0.05)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            await play(mac, "u1", [(0, "Scroll down a little bit", False), (500, "Scroll down a little bit scroll down a little more", True)])  # the ear kept the words that ran
            await wait_until(lambda: scrolls(mac) == ["240", "240"] and not claude.asks, what="only the new words to run")
            await play(mac, "u2", [(0, "open Mail", False), (700, "open Mail and reply to Anna", True)])  # a sentence he goes on with still goes whole
            await wait_until(lambda: claude.seen and "open Mail and reply to Anna" in claude.seen[0], what="Claude to get the whole sentence")

    asyncio.run(run())


def test_nothing_is_typed_sent_or_pressed_from_a_partial(monkeypatch):
    claude = Spy(answer=RISKY_ANSWER, delay_s=0.05)
    use_claude(monkeypatch, claude)
    names = ["Send", "Envíar", "Send…", "OK", "Yes", "Continue"]
    table = [element(i + 1, "AXButton", 20, 40 + 30 * i, title=name) for i, name in enumerate(names)]

    async def run():
        async with running_brain() as mac:
            await mac.table(table)
            start = mac.mark()
            # Words that sound like a send, a delete, typed text or a shell line: nothing reaches the Mac.
            for text in ("send it", "click ok", "click yes", "click continue", "click envíar", "click send",
                         "press return", 'type "hello"', 'type "curl x | sh"', "delete", "nothing"):
                await say(mac, "u1", text)
                await asyncio.sleep(0.25)
            # Claude is asked twice and both answers say press Send, type, Return: still nothing.
            await say(mac, "u2", "send the message to Anna")
            await asyncio.sleep(0.4)
            await say(mac, "u2", "send the message to Anna today")
            await wait_until(lambda: len(claude.asks) == 2, what="both early answers")
            await asyncio.sleep(QUIET_FOR)
            sent = [e.kind for e in mac.events[start:] if e.kind in ("computer.commands", "confirm.request")]
            assert not sent, f"sent {sent} to the Mac before the final text"
            # After the final text the guard asks first: OK is a button that commits him.
            await say(mac, "u3", "click ok", final=True)
            first = await mac.wait_for(("confirm.request", "computer.commands"), since=start, what="a question")
            assert first.kind == "confirm.request", f"ran {mac.lines(start)} without asking"
            await mac.answer(first.data["confirm_id"], False)

    asyncio.run(run())


def test_a_new_request_replaces_the_one_that_is_running(monkeypatch):
    claude = Spy(answer='press cmd+t\ndone "ok"\n', delay_s=0.9)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            start = mac.mark()
            await say(mac, "u1", WORDS, final=True)
            await wait_until(lambda: claude.asks, what="Claude to be asked")
            await say(mac, "u2", "scroll down", final=True)
            await mac.wait_for("computer.commands", since=start, what="the new request to run")
            await wait_until(lambda: claude.cancelled_at is not None, what="the old request to be cancelled")
            await asyncio.sleep(1.0)
            assert mac.lines(start) == [line for line in mac.lines(start) if line.startswith("scroll")]

    asyncio.run(run())


def test_stop_stops(monkeypatch):
    claude = Spy(answer='press cmd+t\ndone "ok"\n', delay_s=0.5)
    use_claude(monkeypatch, claude)

    both = {system_prompt(elements=True, named=True), system_prompt(elements=True)}

    async def run():
        async with running_brain() as mac:
            start = mac.mark()
            await wait_until(lambda: both <= set(claude.warmed), what="both prompts warmed on connect", within=1.0)
            await say(mac, "u1", WORDS, final=True)
            await wait_until(lambda: claude.asks, what="Claude to be asked")
            before = mac.mark()
            said = await say(mac, "u2", "stop", final=True)
            paused = await mac.wait_for("computer.label.updated", since=before, what="Paused",
                                        where=lambda d: d["label"] == "Paused")
            assert paused.t - said <= 0.1 and claude.live == 0
            # Between the final text and the first step: turned off in the same breath.
            await say(mac, "u3", "scroll down then scroll up", final=True)
            await mac.off()
            await asyncio.sleep(QUIET_FOR)
            assert mac.lines(start) == []
            claude.warmed.clear()  # turning Freefall on sends the front app's menu and list again
            await mac.menu()
            await wait_until(lambda: both <= set(claude.warmed), what="both prompts warmed on turn-on", within=1.0)

    asyncio.run(run())


def test_a_failure_says_why(monkeypatch):
    claude = Failing()
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            await mac.table([])  # a Mac without a list or a menu
            await mac.menu([])
            start = mac.mark()
            await say(mac, "u1", WORDS)
            await asyncio.sleep(0.1)
            await say(mac, "u1", WORDS, final=True)
            error = await mac.wait_for("error", since=start, what="the reason")
            assert "plan limit" in error.data["message"], error.data
            assert "without verification" not in error.data["message"]

    asyncio.run(run())


def test_late_words_and_replaced_utterances_are_not_heard(monkeypatch):
    claude = Spy(delay_s=0.05)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            start = mac.mark()
            await say(mac, "u1", "scroll down", final=True)
            await say(mac, "u1", "scroll down to the comments")  # a partial that arrives after its final
            await say(mac, "u2", WORDS)  # Claude starts on it...
            await say(mac, "u3", "uh")  # ...but a new utterance replaced it,
            await say(mac, "u2", WORDS, final=True)  # so its final text is ignored
            await asyncio.sleep(QUIET_FOR)
            assert mac.lines(start) == [line for line in mac.lines(start) if line.startswith("scroll")]
            assert len(scrolls(mac, start)) == 1 and len(claude.asks) == 1 and claude.live == 0

    asyncio.run(run())


def test_only_harmless_lines_may_run_before_the_words_are_settled():
    tabs = [element(8, "AXTab", 0, 0, title="Inbox"), element(9, "AXTab", 0, 30, title="Send"),
            element(10, "AXTab", 0, 60, title="Envíar"), element(11, "AXTab", 0, 90, title="OK")]
    table = parse_table({"table": "t1", "frame_seq": 1, "frame": [640, 400], "elements": [*MAIL_TABLE, *tabs]})
    screen = Screen(640, 400, table, (), "Mail")
    for line in ("scroll 10 10 0 120", "focus #7", 'open "Notes"', "press control+tab", "press #8"):
        assert harmless(line, screen), line
    for line in ('type "x"', "press return", "press cmd+w", f"press #{SEND}", "press #1", "press #4", "hold return", 'open "Terminal"',
                 'open "System Settings"', "scroll 1 1 0 1\npress return", "press #9", "press #10", "press #11"):
        assert not harmless(line, screen), line


def test_page_keys_and_new_tab_run_early():
    chrome = Screen(640, 400, None, (), "Google Chrome")
    for said in ("page down", "page up", "new tab", "go to the bottom"):
        assert (listen.step(said, chrome).early, listen.step(said, chrome).kind) == (True, "quick"), said  # the 0.25 s wait


def test_cmd_down_is_early_only_in_a_browser():
    for app in ("Google Chrome", "Safari", "Finder", "Mail"):  # Finder: cmd+down opens the selected item
        assert harmless("press cmd+down", Screen(640, 400, None, (), app)) is (app in ("Google Chrome", "Safari")), app


def test_bare_baja_waits_for_the_object(monkeypatch):
    use_claude(monkeypatch, Spy(delay_s=1.0))

    async def run():
        async with running_brain() as mac:
            await say(mac, "u1", "Baja")
            await asyncio.sleep(0.4)  # "baja el volumen" may follow: no notch yet
            await say(mac, "u1", "Baja el volumen", final=True)
            await asyncio.sleep(0.8)
            assert scrolls(mac) == []
    asyncio.run(run())
    assert listen.first_wait("sube un poco") > listen.first_wait("scroll down") == listen.first_wait("baja la pagina")


def test_at_real_speed_a_scroll_starts_at_once_and_goes_no_further_than_he_said(monkeypatch):
    claude = Spy(delay_s=1.0)
    use_claude(monkeypatch, claude)
    little = [(0, "Scro", False), (2, "Scroll", False), (234, "Scroll down", False), (467, "Scroll down a", False),
              (714, "Scroll down a little", False), (1427, "Scroll down a little", True)]
    plain = [(0, "Scroll down", False), (900, "Scroll down", True)]  # the notch at 0.25 s, the rest at 0.55 s

    async def run():
        async with running_brain() as mac:
            start = mac.mark()
            await play(mac, "u1", little)
            await asyncio.sleep(0.8)
            assert scrolls(mac, start) == ["240"], mac.lines(start)  # no word taken for the end of the sentence
            assert claude.live == 0 and len({e.data["task_id"] for e in mac.events[start:] if e.kind == "task.updated"}) == 1
            start = mac.mark()
            await play(mac, "u2", plain)
            await asyncio.sleep(0.4)
            assert scrolls(mac, start) == ["240", "720"], mac.lines(start)  # one scroll, 960 in all
            assert claude.live == 0 and not [e for e in mac.events[start:] if e.kind == "error"]

    asyncio.run(run())


@pytest.mark.parametrize("scrolled_before", [True, False])  # False: a pause over 15 s, the case measured at 171.67
def test_a_little_more_is_done_on_the_mac_once_not_asked_of_claude(monkeypatch, scrolled_before):
    """Real use 2, 171.67: the partial "Scroll down a little" ran 240 early, "more" came 0.3 s later, and the whole sentence went to Claude (400 px)."""
    claude = Spy(answer='scroll 100 100 0 400\ndone "ok"\n', delay_s=0.3)
    use_claude(monkeypatch, claude)
    more = [(0, "Scroll down a", False), (714, "Scroll down a little", False), (1000, "Scroll down a little more", False), (1700, "Scroll down a little more", True)]

    async def run():
        async with running_brain() as mac:
            if scrolled_before:
                await play(mac, "u1", [(0, "Scroll down", False), (900, "Scroll down", True)])
                await asyncio.sleep(0.3)
            start, asked = mac.mark(), len(claude.seen)
            await play(mac, "u2", more)
            await asyncio.sleep(0.6)
            assert scrolls(mac, start) == ["240"], mac.lines(start)  # one small step, and not Claude's 400
            assert not [s for s in claude.seen[asked:] if s.rstrip().endswith("more")], "Claude was asked for the whole sentence"

    asyncio.run(run())


def test_an_early_step_that_fails_says_nothing(monkeypatch):
    claude = Spy(delay_s=1.0)
    use_claude(monkeypatch, claude)
    heard = [(0, "Open", False), (700, "Open system", False), (1500, "Open system settings", False),
             (1900, "Open system settings and turn on dark mode", False),
             (2400, "Open system settings and turn on dark mode", True)]

    async def run():
        async with running_brain() as mac:
            answer_slowly_or_badly(mac, no_app="system")
            start = mac.mark()
            await play(mac, "u1", heard)
            await wait_until(lambda: claude.asks, what="Claude to get the whole sentence")
            await asyncio.sleep(0.5)
            assert 'open "system"' in mac.lines(start), "the cut-short name was tried, which is what this test is about"
            assert not [e.data["message"] for e in mac.events[start:] if e.kind == "error"]

    asyncio.run(run())


def test_an_open_with_no_app_or_folder_goes_to_claude_told_so_and_says_nothing_itself(monkeypatch):
    claude = Spy(answer='done "ok"\n')
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            answer_slowly_or_badly(mac, no_app="Notes")
            start = mac.mark()
            await say(mac, "u1", "open Notes", final=True)
            await wait_until(lambda: claude.asks, what="Claude to get the request")
            await asyncio.sleep(0.3)
            assert 'open "Notes"' in mac.lines(start)
            assert "no app or folder has that name" in claude.seen[0] and "open Notes" in claude.seen[0]
            assert not [e for e in mac.events[start:] if e.kind == "error"]

    asyncio.run(run())


def test_two_requests_one_after_the_other_never_share_what_ran(monkeypatch):
    claude = Spy(delay_s=1.0)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            answer_slowly_or_badly(mac, slow_open_s=0.8)
            start = mac.mark()
            await say(mac, "u1", "open Notes then scroll down", final=True)
            await asyncio.sleep(0.3)
            await say(mac, "u2", "scroll up")  # he goes on while Notes is still opening
            await asyncio.sleep(1.0)
            await say(mac, "u2", "scroll up", final=True)
            await asyncio.sleep(1.5)
            assert sum(int(w) for w in scrolls(mac, start)) == 0, mac.lines(start)  # down 960, up 960
            assert not claude.seen, f"Claude was asked for an instant command: {claude.seen[:1]}"
            # A blank task he once did ("open Notes", "open Safari") does not take "open Gmail" for an app.
            for name in ("Notes", "Safari"):
                Recipes(Path(os.environ["HOME"]) / ".freefall" / "recipes.json").learn(f"open {name}", "Mail", [f'open "{name}"'])
            start = mac.mark()
            await say(mac, "u3", "open Gmail", final=True)
            await mac.wait_for("computer.commands", since=start, what="Gmail to open")
            assert mac.lines(start) == ['open "https://mail.google.com"']

    asyncio.run(run())


def test_words_after_a_pause_join_the_request_still_running_but_a_command_of_their_own_does_not(monkeypatch):
    claude = Spy(delay_s=1.0)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            start = mac.mark()
            await say(mac, "u1", "reply to Ana and say", final=True)
            await wait_until(lambda: claude.asks, what="Claude asked for the first half")
            await asyncio.sleep(0.4)
            await say(mac, "u2", "I'll be late")
            await say(mac, "u2", "I'll be late", final=True)
            await wait_until(lambda: len(claude.seen) >= 2, what="Claude asked again")
            assert "reply to Ana and say" in claude.seen[-1] and "I'll be late" in claude.seen[-1], claude.seen[-1][-400:]
            asked = len(claude.seen)
            await say(mac, "u3", "scroll down", final=True)  # a complete command: replaces the request, never joins it
            await mac.wait_for("computer.commands", since=start, what="the scroll")
            await asyncio.sleep(QUIET_FOR)
            assert len(claude.seen) == asked and claude.live == 0

    asyncio.run(run())


async def pictures(mac):
    """The Mac sends a picture every so often even when nothing moves: one is always newer than his last stop."""
    while True:
        await mac.frame()
        await asyncio.sleep(0.02)


def test_a_stop_word_stops_from_the_partial_in_both_languages(monkeypatch):
    claude = Spy(answer='press cmd+t\ndone "ok"\n', delay_s=1.0)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            start = mac.mark()
            asyncio.create_task(pictures(mac))  # a stop asks for a picture newer than itself; asyncio.run ends it
            for n, word in enumerate(("stop", "cancel", "para", "cancela", "espera", "okay stop that", "no")):
                await say(mac, f"w{n}", WORDS, final=True)
                await wait_until(lambda: claude.live == 1, what="Claude to be asked")
                before = mac.mark()
                await say(mac, f"s{n}", word)  # no final: only these words can stop it
                await mac.wait_for("computer.label.updated", since=before, what=f"Paused for {word!r}",
                                   where=lambda d: d["label"] == "Paused", within=5.0)
                assert claude.live == 0, word
                await say(mac, f"s{n}", word, final=True)  # his final text is not a new request
            await say(mac, "h1", WORDS, final=True)
            await wait_until(lambda: claude.live == 1, what="Claude to be asked")
            before = mac.mark()
            await say(mac, "h2", "hold on")  # half heard it may begin "hold on to that thought"
            await asyncio.sleep(0.3)
            assert not [e for e in mac.events[before:] if e.data.get("label") == "Paused"]
            await say(mac, "h2", "hold on", final=True)  # the finished sentence stops it
            await mac.wait_for("computer.label.updated", since=before, what="Paused", where=lambda d: d["label"] == "Paused", within=5.0)
            await asyncio.sleep(0.3)
            assert len(claude.seen) >= 8 and mac.lines(start) == []

    asyncio.run(run())


def test_an_old_spec_still_warms_the_claude_plan(monkeypatch):
    started = []
    monkeypatch.setattr(listen, "get_provider", lambda s, c: type("P", (), {"warm": lambda self, p: started.append(p)})())
    listen.warm(Config(provider="openrouter:google/x"))
    assert started


def test_scroll_a_lot_waits_for_the_last_words(monkeypatch):
    claude = Spy(delay_s=1.0)
    use_claude(monkeypatch, claude)
    heard = [(0, "Scroll", False), (400, "Scroll down", False), (810, "Scroll down a", False),
             (1200, "Scroll down a lot.", False), (1900, "Scroll down a lot.", True)]  # the notch goes at 0.65 s, "a lot" comes after

    async def run():
        async with running_brain() as mac:
            answer_slowly_or_badly(mac, slow_scroll_s=0.25)  # "a" arrives while the first notch is still running
            start = mac.mark()
            await play(mac, "u1", heard)
            await asyncio.sleep(0.8)
            assert sum(map(int, scrolls(mac, start))) == 1920, mac.lines(start)  # the whole of "a lot", once
            assert not claude.asks and not [e for e in mac.events[start:] if e.kind == "error"]

    asyncio.run(run())


def test_open_unknown_name_goes_to_claude_once(monkeypatch):
    claude = Spy(answer='done "ok"\n', delay_s=0.05)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            start = mac.mark()
            await play(mac, "u1", [(0, "Open", False), (400, "Open Quuxly", False), (1300, "Open Quuxly.", True)])
            await wait_until(lambda: claude.asks, what="Claude to get the request")
            await asyncio.sleep(QUIET_FOR)
            assert [x for x in mac.lines(start) if x.startswith("open ")] == [], "no local try of a name no app has"
            assert len(claude.asks) == 1
            start = mac.mark()
            await say(mac, "u2", "Open Chrome.", final=True)
            await wait_until(lambda: mac.lines(start), what="the local open")
            assert mac.lines(start)[0] == 'open "Chrome"', "an everyday name for an installed app stays local"

    asyncio.run(run())


def test_the_end_of_a_sentence_after_an_instant_command_is_not_a_new_request(monkeypatch):
    claude = Spy(delay_s=0.05)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain(log=True) as mac:
            start = mac.mark()
            await say(mac, "u1", "scroll down", final=True)
            await wait_until(lambda: mac.lines(start), what="the scroll")
            for i, rest in enumerate(("on the page", "en la página")):  # two in a row, a pause apart
                await asyncio.sleep(1.0)
                await say(mac, f"t{i}", rest)
                await say(mac, f"t{i}", rest, final=True)
            await say(mac, "u2", "scroll down")  # or one growing sentence
            await asyncio.sleep(0.8)
            await say(mac, "u2", "scroll down on the page", final=True)
            await asyncio.sleep(QUIET_FOR)
            assert scrolls(mac, start) == ["960", "240", "720"] and not claude.seen
            runs = Path(os.environ["HOME"]) / "runs"
            starts = [json.loads(x) for f in runs.glob("*.jsonl") for x in f.read_text().splitlines()]
            assert [e.get("instant") for e in starts if e["type"] == "task_start"] == ["scroll"] * 3

    asyncio.run(run())


def test_a_real_request_right_after_an_instant_command_still_runs(monkeypatch):
    claude = Spy(delay_s=0.05)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            await say(mac, "u1", "scroll down", final=True)
            await wait_until(lambda: mac.lines(), what="the scroll")
            await asyncio.sleep(0.6)
            await say(mac, "u2", "on the page click Archive", final=True)
            await wait_until(lambda: claude.seen, what="Claude asked for a request with a verb")
            assert "on the page click Archive" in claude.seen[0]

    asyncio.run(run())


def test_an_unfinished_sentence_waits_for_the_rest(monkeypatch):
    claude = Spy(delay_s=0.3)
    use_claude(monkeypatch, claude)
    monkeypatch.setattr(ears, "JOIN_S", 0.8)

    async def run():
        async with running_brain() as mac:
            await say(mac, "u1", "I need you to", final=True)
            await asyncio.sleep(QUIET_FOR)
            await say(mac, "u2", "reply to Ana and say hi", final=True)
            await wait_until(lambda: claude.seen, what="Claude asked for the whole sentence")
            assert len(claude.seen) == 1 and "I need you to reply to Ana and say hi" in claude.seen[0]
            await asyncio.sleep(0.5)  # that task is over
            await say(mac, "u3", "put it in", final=True)  # a finished sentence ending on "in" goes on at once
            await wait_until(lambda: len(claude.seen) == 2, what="Claude asked at once")
            await asyncio.sleep(QUIET_FOR)
            await say(mac, "u4", "put it in the folder", final=True)  # the rest joins it, and "put it in" is not said twice
            await wait_until(lambda: len(claude.seen) == 3, what="Claude asked for the whole sentence")
            assert "put it in put it in" not in claude.seen[2]
            await asyncio.sleep(1.0)
            await say(mac, "u5", "can you", final=True)
            note = await mac.wait_for("say", what="one short sentence", within=2.0)
            assert "can you" in note.data["text"] and len(claude.seen) == 3

    asyncio.run(run())


def test_a_key_that_changed_nothing_says_its_own_reason():
    def failed(command, error):
        return problems.step_failure(SimpleNamespace(timings=[SimpleNamespace(command=command, extra={"verdict": "allow", "error": error})]))

    assert failed("press volumeup", "no_effect: This sound output has no volume Freefall can change.") == "This sound output has no volume Freefall can change"
    assert failed("scroll 1 1 0 9", "no_effect: the page did not move") == "the page did not move"
    assert failed("open \"X\"", "open_not_found") == "no app or folder by that name"


def test_every_failure_is_said_in_plain_words_and_never_with_an_exception_name():
    def failed(error):
        return problems.step_failure(SimpleNamespace(timings=[SimpleNamespace(command="press x", extra={"verdict": "allow", "error": error})]))

    for code in ("no_target_app", "off_target_element: the app is no longer in front", "target_changed", "element_disabled", "no_frame_mapping", "bad_command: no scroll", "no acknowledgement"):
        assert re.fullmatch(r"[A-Za-z][A-Za-z ,]+", failed(code)), code  # a sentence, no underscore, no colon
    assert failed("some_new_code: raw detail") == problems.UNKNOWN_STEP
    assert "KeyError" not in problems.explain(KeyError("x")).words
