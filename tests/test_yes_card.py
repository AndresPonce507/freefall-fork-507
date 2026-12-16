"""The Yes card names the button, the app, the person and the first words; a spoken yes only says where the Yes is."""
import asyncio
import json

from test_server import client

from freefall.commands import Command
from freefall.config import Config
from freefall.elements import ElementTable
from freefall.safety.offline import Verdict
from freefall.server import dispatch
from freefall.server.session import Session

DRAFT = "Hi Maria, the invoice for $4,500 is attached, please confirm the wire by Friday and tell me if anything is wrong"
SEND = {"role": "AXButton", "title": "Send", "x": 1, "y": 1, "w": 8, "h": 8}
MAIL = {1: SEND, 2: {"role": "AXTextField", "title": "To:", "value": "maria@example.com"}, 3: {"role": "AXTextArea", "value": DRAFT, "focused": True}}


def ask_from_mail(s):
    s.front, s.cmd_id = "Mail", "c_1"
    s.elements.put(ElementTable("t", 1, 128, 96, MAIL, title="New Message"))
    return asyncio.create_task(dispatch.WireGate(s, None).ask(Command("el_press", {"element": SEND}, "press #1"), Verdict("confirm", "send")))


def test_the_card_names_the_button_the_app_the_person_and_the_first_words_and_they_go_nowhere_else(monkeypatch):
    monkeypatch.setattr(dispatch, "ASK_S", 0.2)

    async def run():
        async with client() as (ws, s):
            kept, seen = [], []
            s.telemetry = type("Log", (), {"event": lambda _, *a, **k: kept.append((a, k))})()
            work = ask_from_mail(s)
            async with asyncio.timeout(3):
                while not seen or seen[-1]["type"] != "say":  # the question runs out, and he is told
                    seen.append(json.loads(await ws.recv()))
            await work
            card = next(e["data"] for e in seen if e["type"] == "confirm.request")
            assert card["summary"] == 'Press the button "Send" in Mail' and card["detail"] == f'maria@example.com \u00b7 "{DRAFT[:60]}"'
            rest = json.dumps([e for e in seen if e["type"] != "confirm.request"] + kept)
            assert kept and "Maria" not in rest and "maria@" not in rest and "invoice" not in rest

    asyncio.run(run())


def test_a_spoken_yes_is_told_where_the_yes_is_and_approves_nothing():
    async def heard(counting):
        s = Session(Config())
        told, answers = [], []

        async def emit(kind, **data):
            told.append((kind, data))

        s.emit, s.resolve, s.status, s.asking = emit, lambda key, value: answers.append(value), "Waiting for you", {"q"}
        dispatch.counting.update(counting)
        try:
            await s.ears.hear("u", "yes", True)
            await asyncio.gather(*s.ears.finals, return_exceptions=True)
        finally:
            dispatch.counting.clear()
        assert not answers and s.asking == {"q"}  # the question still waits for his click
        return told

    async def run():
        assert await heard(()) == [("say", {"text": "Click Yes on the screen."})]
        assert await heard({"q"}) == []  # a countdown has no Yes to click

    asyncio.run(run())
