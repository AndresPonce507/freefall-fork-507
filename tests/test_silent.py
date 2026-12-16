import asyncio

import pytest
from test_brain import make
from test_early import FRAME, Turn
from test_issues import listed, tele

from freefall.brain import first_word
from freefall.providers.fake import FakeProvider
from freefall.server.early import FirstAnswer, Started

ASK = "Click on that first article"  # real use: turn 1 had 112 elements and no word for 8 s


class Silent(FakeProvider):
    silent = 1  # requests that never write a word

    async def stream(self, *args, **kwargs):
        if len(self.calls) < self.silent:
            self.calls.append({})
            await asyncio.Event().wait()
        async for chunk in super().stream(*args, **kwargs):
            yield chunk


def run(monkeypatch, provider, wait=3, telemetry=None):
    monkeypatch.setattr(first_word, "FIRST_WORD_S", 0.05)
    brain, _, _, _ = make("")
    brain.provider, brain.telemetry = provider, telemetry
    return asyncio.run(asyncio.wait_for(brain.run(ASK), wait))


def test_a_first_request_with_no_word_is_asked_again_once_and_listed_as_slow(monkeypatch, tmp_path, capsys):
    provider = Silent(script='done "ok"\n')
    assert run(monkeypatch, provider, telemetry=tele(tmp_path)).status == "done" and len(provider.calls) == 2
    assert [(p["kind"], p["asked"], p["why"]) for p in listed(capsys)] == [("slow", ASK, "no first words for 0.05 s, asked again")]


def test_a_second_silent_request_is_not_asked_a_third_time(monkeypatch):
    provider = Silent(script="done\n")
    provider.silent = 2
    with pytest.raises(TimeoutError):
        run(monkeypatch, provider, 0.4)
    assert len(provider.calls) == 2


def test_a_taken_early_answer_that_stays_silent_is_cancelled_and_the_planner_asked(monkeypatch):
    held = Turn("")
    run(monkeypatch, FirstAnswer(Started(ASK, FRAME, None, held), FakeProvider(script='done "ok"\n')))
    assert held.cancels == 1
