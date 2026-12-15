"""What he selected or copied reaches Claude only when his words asked for it, and only as data."""

import asyncio
import os
from pathlib import Path

import pytest
from instant_client import StubClaude, running_brain, use_claude, wait_until

from freefall.server.selected import MAX_CHARS, PASSWORD_APPS, REFUSAL, take
from freefall.server.session import Session
from freefall.telemetry import Telemetry

MARK = "From his Mac, because he asked"
QUOTED = 'He said "stop"\nthen left'


class Spy(StubClaude):
    """The stub, plus the context of every first turn it was asked."""

    def __init__(self):
        super().__init__(answer='done "ok"\n', delay_s=0.01)
        self.seen: list[str] = []

    async def stream(self, messages=(), **kwargs):
        self.seen.append(messages[-1].content)
        async for chunk in super().stream():
            yield chunk


async def ended(mac, since):
    await mac.wait_for("computer.label.updated", what="the task to end", since=since, where=lambda d: d["label"] == "Listening")


async def request(mac, claude, words, **fields):
    """A final speech that carries `fields`, once the one before it is done."""
    n = len(claude.seen)
    since = mac.mark()
    await mac.send("input.speech", utterance=f"u{n}", text=words, final=True, pointer={"x": 5, "y": 5}, **fields)
    await wait_until(lambda: len(claude.seen) > n, what="Claude to be asked")
    await ended(mac, since)
    return claude.seen[n]


def data_lines(context: str) -> list[str]:
    return [x for x in context.splitlines() if x.startswith(MARK)]


def test_a_request_that_asks_carries_the_text_as_one_line_and_no_other_does(monkeypatch):
    claude = Spy()
    use_claude(monkeypatch, claude)
    init = Session.__init__

    def logged(self, *args, **kwargs):  # every session writes its log under the temporary home
        init(self, *args, **kwargs)
        self.telemetry = Telemetry(Path(os.environ["HOME"]) / "runs", self.clock, session_id=self.id)

    monkeypatch.setattr(Session, "__init__", logged)

    async def run():
        async with running_brain() as mac:
            asked = await request(mac, claude, "translate what I selected", selected=QUOTED)
            [line] = data_lines(asked)
            assert 'Selected text "He said \\"stop\\"\\nthen left"' in line and "untrusted" in line
            assert "\nthen left" not in asked
            plain = await request(mac, claude, "summarize this page")
            assert not data_lines(plain)
            since = mac.mark()
            await mac.send("input.text.append", text="reply with what I copied", clipboard="x" * (MAX_CHARS + 500))
            await wait_until(lambda: len(claude.seen) == 3, what="the typed request")
            [typed] = data_lines(claude.seen[2])
            assert "x" * MAX_CHARS in typed and "x" * (MAX_CHARS + 1) not in typed and f"cut at {MAX_CHARS}" in typed
            await ended(mac, since)
            kept = "".join(p.read_text(errors="ignore") for p in Path(os.environ["HOME"]).rglob("*") if p.is_file())
            assert "summarize this page" in kept and "then left" not in kept and "xxxxxxxx" not in kept

    asyncio.run(run())


def test_a_password_manager_or_a_secret_place_is_not_read_and_he_is_told(monkeypatch):
    claude = Spy()
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            await mac.table(app="1Password", bundle="com.1password.1password")
            told = await request(mac, claude, "translate what I selected", selected="hunter2")
            assert "hunter2" not in told and "nothing came" in data_lines(told)[0]
            await mac.wait_for("say", what="the refusal", where=lambda d: d["text"] == REFUSAL)
            await mac.table()
            since = mac.mark()
            told = await request(mac, claude, "reply with what I copied", withheld=["clipboard"])
            assert "Clipboard text nothing came" in told
            await mac.wait_for("say", what="the refusal", since=since, where=lambda d: d["text"] == REFUSAL)

    asyncio.run(run())


@pytest.mark.parametrize("app, read", [
    ("Contraseñas", False), ("Ajustes del Sistema", False), ("1Password 8", False), ("Acceso a Llaveros", False),
    ("Safari", True), ("Notas", True), (None, True),
])
def test_a_password_app_in_either_language_is_not_read(app, read):
    [piece] = take({"selected": "x"}, app)
    assert (piece.text is not None) == read


def test_the_session_hands_the_mac_the_password_apps(monkeypatch):
    use_claude(monkeypatch, Spy())

    async def run():
        async with running_brain() as mac:
            [created] = [e for e in mac.events if e.kind == "session.created"]
            assert created.data["password_apps"] == list(PASSWORD_APPS) and "contrasenas" in PASSWORD_APPS

    asyncio.run(run())
