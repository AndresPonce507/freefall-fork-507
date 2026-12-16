"""Early start: answers asked for on partial text, held until the words settle.

No model and no process: `ask` is a fake whose turns stream what the test lets them.
"""
import asyncio
import logging

import pytest

from freefall.elements import ElementTable
from freefall.providers.base import Ended
from freefall.server.early import EarlyStart, FirstAnswer, Started, words
from freefall.types import Frame

FRAME = Frame(jpeg=b"", width=64, height=48, t=0.0)


class Turn:
    """Writes `first` at once, then `rest` once `go` is set; `fail` breaks it after `first`."""

    def __init__(self, first: str, rest: str = "", fail: bool = False):
        self.first, self.rest, self.fail, self.go, self.cancels = first, rest, fail, asyncio.Event(), 0

    def __aiter__(self):
        return self._run()

    async def _run(self):
        if self.first:
            yield self.first
        if self.fail:
            raise RuntimeError("stream broke")
        await self.go.wait()
        if self.rest:
            yield self.rest

    async def cancel(self):
        self.cancels += 1


class Asker:
    def __init__(self, answers: dict[str, tuple[str, str]] | None = None, tables=None, fail=()):
        self.answers, self.tables, self.fail, self.turns = answers or {}, tables or {}, fail, {}

    def __call__(self, text: str):
        self.turns[text] = Turn(*self.answers.get(text, ("press #1\n", "")), fail=text in self.fail)
        return Started(text, FRAME, self.tables.get(text), self.turns[text])


async def settle():
    for _ in range(5):
        await asyncio.sleep(0)


def test_a_partial_of_three_words_starts_one_request_and_the_last_words_follow_the_gap():
    async def run():
        ask = Asker()
        early = EarlyStart(ask, safe=lambda _: True, fresh_s=0.05, quiet_s=0.02)
        early.hear("reply to")
        early.hear("reply to this")
        early.hear("Reply to this, please.")
        early.hear("reply to this email")  # right after a request: waits
        early.hear("reply to this email to bob")  # and is replaced by newer words
        assert list(ask.turns) == ["reply to this"]
        await asyncio.sleep(0.12)
        assert list(ask.turns) == ["reply to this", "reply to this email to bob"]

    asyncio.run(run())


def test_an_ask_right_after_another_starts_with_no_fixed_wait():
    async def run():
        ask = Asker()
        early = EarlyStart(ask, safe=lambda _: True)
        early.hear("reply to this")
        early.hear("reply to this email")  # right after a request: still no timer
        await settle()
        assert list(ask.turns) == ["reply to this", "reply to this email"]

    asyncio.run(run())


def test_a_limit_that_ends_a_held_ask_stops_later_asks_and_ends_the_request():
    class Limit(Turn):
        async def _run(self):
            raise Ended("limit")
            yield ""

    class Real:
        calls = 0

        async def stream(self, *_, **__):
            self.calls += 1
            yield "real\n"

    async def run():
        asked, real = [], Real()

        def ask(text):
            asked.append(text)
            return Started(text, FRAME, None, Limit(""))

        early = EarlyStart(ask, safe=lambda _: True)
        early.hear("reply to this")
        await settle()
        early.hear("reply to this email")
        await settle()
        started = early.take("reply to this email")
        assert asked == ["reply to this"] and started is not None
        with pytest.raises(Ended):
            [c async for c in FirstAnswer(started, real).stream([])]
        assert real.calls == 0

    asyncio.run(run())


def test_the_settled_text_takes_over_the_request_already_streaming():
    async def run():
        ask = Asker({"scroll down a bit": ("press #1\n", "press #2\n")})
        early = EarlyStart(ask, safe=lambda _: True)
        early.hear("scroll down a bit")
        await settle()
        started = early.take("Scroll down a bit please")
        assert started is not None and started.text == "scroll down a bit"
        chunks = aiter(started.turn)
        assert await asyncio.wait_for(anext(chunks), 1) == "press #1\n"  # written before he finished
        ask.turns["scroll down a bit"].go.set()
        assert [c async for c in chunks] == ["press #2\n"]

    asyncio.run(run())


def test_different_words_return_none_and_cancel_the_rest():
    async def run():
        ask = Asker()
        early = EarlyStart(ask, safe=lambda _: True, fresh_s=0)
        early.hear("reply to this")
        early.hear("reply to Bob")  # the recogniser changed its mind
        assert early.take("send it to bob") is None
        await settle()
        assert [t.cancels for t in ask.turns.values()] == [1, 1]

    asyncio.run(run())


def test_two_answers_release_only_their_safe_shared_lines_once():
    async def run():
        ask = Asker({
            "open the notes app": ("open Notes\nscr", "oll down\nclick 1 2\npress #9\n"),
            "open the notes": ("open Notes\nscroll", " down\nclick 1 2\npress #9\n"),
        })
        early = EarlyStart(ask, safe=lambda line: not line.startswith("click"), fresh_s=0)
        early.hear("open the notes")
        early.hear("open the notes app")
        await settle()
        assert early.agreed() == ["open Notes"]  # the second line is still being written
        assert early.agreed() == []
        for turn in ask.turns.values():
            turn.go.set()
        await settle()
        assert early.agreed() == ["scroll down"]  # the click is not safe, nor is anything after it
        assert early.agreed() == []
        started = early.take("open the notes app")
        assert started is not None
        assert "".join([c async for c in started.turn]) == "click 1 2\npress #9\n"  # lines already run are not repeated

    asyncio.run(run())


def test_drop_cancels_everything():
    async def run():
        ask = Asker()
        early = EarlyStart(ask, safe=lambda _: True, fresh_s=0)
        early.hear("reply to this")
        early.hear("reply to this email")
        await early.drop()
        assert [t.cancels for t in ask.turns.values()] == [1, 1]
        assert early.take("reply to this email") is None
        ask = Asker()
        early = EarlyStart(ask, safe=lambda _: True, fresh_s=0)
        early.hear("reply to this")
        assert early.take("reply to this") is not None  # handed over; the brain never streams it
        await early.drop()
        assert [t.cancels for t in ask.turns.values()] == [1]

    asyncio.run(run())


def test_take_keeps_a_final_answer_that_has_not_yet_written_the_released_lines():
    async def run():
        ask = Asker({
            "open the notes": ("open Notes\n", ""),
            "open the notes app": ("open Notes\n", ""),
            "open the notes app and write": ("", "open Notes\ntype hello\n"),  # asked last, still thinking
            "open the notes app and quit": ("", "quit Notes\n"),
        })
        early = EarlyStart(ask, safe=lambda _: True, fresh_s=0)
        early.hear("open the notes")
        early.hear("open the notes app")
        await settle()
        assert early.agreed() == ["open Notes"]
        early.hear("open the notes app and write")
        started = early.take("open the notes app and write")
        assert started is not None and early.ran == ("open Notes",)
        ask.turns["open the notes app and write"].go.set()
        assert "".join([c async for c in started.turn]) == "type hello\n"
        early.hear("open the notes")
        early.hear("open the notes app")
        await settle()
        assert early.agreed() == ["open Notes"]
        early.hear("open the notes app and quit")
        started = early.take("open the notes app and quit")  # it will not write the line that ran
        assert started is not None
        real = type("Real", (), {"stream": lambda *_, **__: _chunks("real\n")})()
        ask.turns["open the notes app and quit"].go.set()
        assert [c async for c in FirstAnswer(started, real).stream([])] == ["real\n"]

    asyncio.run(run())


async def _chunks(*parts):
    for part in parts:
        yield part


def test_a_failed_request_is_cancelled_when_it_is_removed():
    async def run():
        ask = Asker(fail={"reply to this"})
        early = EarlyStart(ask, safe=lambda _: True, fresh_s=0)
        early.hear("reply to this")
        await settle()
        early.hear("reply to this email")  # removes the failed one
        await settle()
        assert ask.turns["reply to this"].cancels == 1

    asyncio.run(run())


def test_answers_written_for_different_tables_never_agree_on_an_element_number():
    t1 = ElementTable("t1", 1, 64, 48, {3: {"role": "AXRadioButton", "title": "Inbox"}})
    t2 = ElementTable("t2", 2, 64, 48, {3: {"role": "AXRadioButton", "title": "Junk"}})

    async def run():
        ask = Asker(tables={"go to the inbox": t1, "go to the inbox tab": t2, "go to the inbox tab now x": t2})
        early = EarlyStart(ask, safe=lambda _: True, fresh_s=0)
        early.hear("go to the inbox")
        early.hear("go to the inbox tab")
        await settle()
        assert early.agreed() == []  # "#3" is Inbox in one and Junk in the other
        early.hear("go to the inbox tab now x")
        await settle()
        assert early.agreed() == ["press #1"] and early.table is t2

    asyncio.run(run())


def test_a_trailing_word_that_can_be_the_message_still_counts():
    assert words("reply to Anna ok") == ("reply", "to", "anna", "ok")
    assert words("tell her I think so") == ("tell", "her", "i", "think", "so")


def test_an_ask_ending_open_waits_for_its_words_to_settle_and_a_newer_partial_replaces_it():
    async def run():
        ask = Asker()
        early = EarlyStart(ask, safe=lambda _: True, settle_s=0.03)
        early.hear("send an email to")
        await asyncio.sleep(0.01)
        early.hear("send an email to bob")  # newer words: the open one is never asked
        assert list(ask.turns) == ["send an email to bob"]
        early.hear("send an email to bob saying")
        await asyncio.sleep(0.06)  # unchanged for settle_s: asked
        assert list(ask.turns) == ["send an email to bob", "send an email to bob saying"]

    asyncio.run(run())


def test_replaying_every_prefix_of_a_sentence_asks_nothing_that_ends_open():
    async def run():
        ask = Asker()
        early = EarlyStart(ask, safe=lambda _: True, fresh_s=0, settle_s=0.05)
        said = ["send", "an", "email", "to", "bob", "saying", "that", "the", "report", "is", "ready"]
        for n in range(1, len(said) + 1):
            early.hear(" ".join(said[:n]))
        await settle()
        assert list(ask.turns) == [" ".join(said[:n]) for n in (3, 5, 9, 10, 11)]  # "...to", "...saying", "...that", "...the" skipped

    asyncio.run(run())


def test_one_line_tells_how_many_asks_were_made_cancelled_and_taken_and_holds_no_words(caplog):
    async def run():
        early = EarlyStart(Asker(), safe=lambda _: True, fresh_s=0, max_live=2)
        for text in ("reply to this", "reply to this email", "reply to this email today"):
            early.hear(text)
        await settle()
        early.take("reply to this email today")
        await early.drop()

    with caplog.at_level(logging.INFO, logger="freefall.early"):
        asyncio.run(run())
    assert [r.getMessage() for r in caplog.records] == ["early asks=3 cancelled=2 outcome=taken ran=0"]


def test_a_named_line_is_released_at_its_closing_quote_and_a_later_word_after_it_stops_the_take():
    async def run():
        ask = Asker({"open the safari app": ('open "Safari"', ' "Mail"\n'), "open the safari": ('open "Safari"', "\n")})
        early = EarlyStart(ask, safe=lambda _: True, fresh_s=0)
        early.hear("open the safari")
        early.hear("open the safari app")
        await settle()
        assert early.agreed() == ['open "Safari"']  # no newline yet
        ask.turns["open the safari app"].go.set()
        await settle()
        assert early.take("open the safari app") is None  # not whole after all
    asyncio.run(run())
