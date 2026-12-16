"""One command at a time: a command of his own replaces the request before it, the rest of a sentence still joins, and the small scroll words never reach Claude."""
import asyncio

from instant_client import running_brain, use_claude, wait_until
from test_listen import QUIET_FOR, Spy, pictures, say, scrolls

from freefall import apps
from freefall.config import Config
from freefall.server import joins, keep
from freefall.server.session import Session


async def ask(mac, claude, text):
    """He says `text` and Claude is asked for it (the nth ask is the one after the last)."""
    n = len(claude.seen)
    await say(mac, text, text, final=True)  # the words are its name
    await wait_until(lambda: len(claude.seen) > n, what=f"Claude to be asked for {text!r}")
    return claude.seen[-1]


def test_a_new_command_replaces_the_running_request(monkeypatch):
    claude = Spy(delay_s=1.0)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            await ask(mac, claude, "reply to Ana about the invoice")
            asked = await ask(mac, claude, "open the settings page")  # a command of its own, 0.1 s later
            assert "settings page" in asked and "Ana" not in asked, asked[-300:]
            await wait_until(lambda: claude.cancelled_at is not None, what="the first request to be cancelled")
            await asyncio.sleep(0.2)
            asked = await ask(mac, claude, "send the report")  # and again, while that one runs
            assert "settings page" not in asked

    asyncio.run(run())


def test_the_rest_of_a_sentence_still_joins(monkeypatch):
    claude = Spy(delay_s=0.8)
    use_claude(monkeypatch, claude)
    monkeypatch.setattr(apps, "installed", list)  # no app by that name: "open Safari" goes to Claude here, so the rest has a request to join

    async def run():
        async with running_brain() as mac:
            for first, rest in (("open Safari", "and go to bbc.com"), ("click the first one", "no, the second one"),
                                ("send an email to Maria", "saying I'll be late")):
                await ask(mac, claude, first)
                asked = await ask(mac, claude, rest)
                assert first in asked and rest in asked, (first, asked[-300:])
            third = await ask(mac, claude, "and tell her sorry")  # a request never grows past two utterances
            assert "tell her sorry" in third and "Maria" not in third, third[-300:]

    asyncio.run(run())


def test_small_scroll_words_run_on_the_mac(monkeypatch):
    claude = Spy(delay_s=0.05)
    use_claude(monkeypatch, claude)
    rows = [("Scroll down a tiny bit", "240"), ("Tiny bit less", "120"), ("more", "180"),
            ("Scroll down the same amount", "180"), ("scroll down less", "90"), ("un poquito", "90"), ("menos", "45"),
            ("Do you want to have more kids just so scroll down", "960")]  # the last: his words, then the command

    async def run():
        async with running_brain() as mac:
            start = mac.mark()
            for n, (said, dy) in enumerate(rows):
                await say(mac, f"u{n}", said, final=True)
                await wait_until(lambda n=n: len(scrolls(mac, start)) > n, what=f"{said!r} to scroll")
                assert scrolls(mac, start)[n] == dy, (said, scrolls(mac, start))
            start = mac.mark()
            for n in range(3):  # said three times fast: three scrolls, not one request
                await say(mac, f"f{n}", "scroll down", final=True)
                await asyncio.sleep(0.25)
            await wait_until(lambda: len(scrolls(mac, start)) == 3, what="three scrolls")
            await asyncio.sleep(QUIET_FOR)
            assert not claude.seen, "none of it went to Claude"
        s = Session(Config())
        for said in ("don't scroll down", "how do I scroll down", "type scroll down", "he said scroll down", "he did not mean it just so scroll down"):
            assert joins.overheard(said, s) == said, said

    asyncio.run(run())


def test_keep_scrolling_goes_on_until_he_says_stop(monkeypatch):
    claude = Spy(delay_s=0.05)
    use_claude(monkeypatch, claude)
    monkeypatch.setattr(keep, "STEP_S", 0.05)

    def end_of_page(mac, at):
        """The Mac answers "Already at the bottom" once `at[0]` scrolls have gone out."""
        real = mac.send

        async def send(kind, **data):
            if kind == "computer.command.results" and len(scrolls(mac)) >= at[0]:
                data["results"] = [dict(r, observed={"reply": "Already at the bottom"}) for r in data["results"]]
            return await real(kind, **data)

        mac.send = send

    async def run():
        async with running_brain() as mac:
            frames = asyncio.create_task(pictures(mac))  # a stop asks for a newer picture before the next step
            at = [10**6]
            end_of_page(mac, at)
            start = mac.mark()
            await say(mac, "u1", "Scroll down a tiny bit", final=True)
            await wait_until(lambda: scrolls(mac, start), what="the first scroll")
            await say(mac, "u2", "Good now keep scrolling down the same amount", final=True)
            await say(mac, "u2b", "Until I stop", final=True)  # the end of that sentence: it belongs to the scrolling
            await wait_until(lambda: len(scrolls(mac, start)) >= 5, what="it to scroll on by itself")
            assert not claude.seen
            assert set(scrolls(mac, start)[1:]) == {"80"}, "a step is at most a fifth of the 400 px page"
            assert len({e.data["task_id"] for e in mac.events[start:] if e.kind == "task.updated"}) == 2, "one running task"
            await say(mac, "u3", "stop", final=True)
            await asyncio.sleep(0.2)
            seen = len(scrolls(mac, start))
            await asyncio.sleep(QUIET_FOR)
            assert len(scrolls(mac, start)) == seen, "it went on after stop"
            # Any other command ends it, and runs.
            await say(mac, "u4", "keep scrolling", final=True)
            await wait_until(lambda: len(scrolls(mac, start)) >= seen + 2, what="it to scroll on again")
            await ask(mac, claude, "open the next article")
            seen = len(scrolls(mac, start))
            await asyncio.sleep(QUIET_FOR)
            assert len(scrolls(mac, start)) == seen
            # The end of the page, and the time limit, end it quietly.
            start, at[0] = mac.mark(), len(scrolls(mac)) + 3
            await say(mac, "u6", "keep scrolling down", final=True)
            await asyncio.sleep(QUIET_FOR * 2)
            assert len(scrolls(mac, start)) == 3 and not [e for e in mac.events[start:] if e.kind == "error"]
            at[0], start = 10**6, mac.mark()  # the Mac moves again
            monkeypatch.setattr(keep, "MAX_S", 0.3)
            await say(mac, "u7", "keep scrolling down", final=True)
            await asyncio.sleep(QUIET_FOR * 3)
            seen = len(scrolls(mac, start))
            await asyncio.sleep(0.2)
            assert 2 <= seen <= 8 and len(scrolls(mac, start)) == seen
            frames.cancel()

    asyncio.run(run())
