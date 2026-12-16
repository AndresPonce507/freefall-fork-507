import asyncio
import json
from unittest.mock import AsyncMock

from freefall.commands import parse_line
from freefall.config import Config
from freefall.server.dispatch import WireSink
from freefall.server.session import Session
from freefall.types import Frame


def test_each_step_names_what_it_does_and_never_the_text_it_types():
    sent, ws = [], AsyncMock()
    ws.send.side_effect = lambda data: sent.append(json.loads(data))
    async def run():
        s = Session(Config(provider="fake", decider="fake"), ws)
        s.cmd_id, s.request = "c1", AsyncMock(return_value={"ok": True})
        s.ring.push(Frame(b"j", 400, 300, s.clock.now()), seq=1)
        for line in ('click 20 14, "Send"', 'type "my secret words"', 'type "my secret words"'):
            await WireSink(s).execute(parse_line(line), s.ring.newest())
    asyncio.run(run())
    labels = [e["data"] for e in sent if e["type"] == "computer.label.updated"]
    assert labels == [{"label": "Working", "detail": 'Clicking "Send"'}, {"label": "Working", "detail": "Typing"}]  # a repeat says nothing new
    assert "secret" not in json.dumps(sent)
