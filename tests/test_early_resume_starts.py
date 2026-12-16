import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from freefall.config import Config
from freefall.server.session import Session


def test_claude_starts_at_once_when_the_one_clause_that_already_ran_grows():
    async def run():
        s, asked = Session(Config()), []
        s.ears._ask, h = lambda h, t: asked.append(t) or 1 / 0, s.ears.h
        h.k, h.ran_words = 1, [("open", "safari")]
        s.ears._head_start(h, "open safari and find the cheapest flight to Lima")
        assert len(asked) == 1
    asyncio.run(run())


def test_a_bump_resume_looks_from_when_he_stopped_and_a_spoken_continue_asks_for_a_new_look():
    s, seen = Session(Config()), []
    s.start, s.clock.now, s.resume.now = AsyncMock(side_effect=lambda *a, **k: seen.append(s.fresh_after)), lambda: 50.0, lambda: 50.0
    s.resume.pause = s.resume.cut = cut = SimpleNamespace(last=40.0, text="t", key=1, ran=(), app=None, posting=None)
    asyncio.run(s.resume._back())
    asyncio.run(s.resume._take_up(cut, "go"))
    assert 40.0 < seen[0] < 40.2 and seen[1] == 50.0
