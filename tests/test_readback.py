"""Read it back: the phrases, the guard, and who gets the request when the Mac cannot read."""
import asyncio

import pytest
from instant_client import running_brain, use_claude, wait_until
from test_listen import QUIET_FOR, Spy, say
from test_offline_gate import el, table

from freefall import instant
from freefall.commands import MUTATING, parse_line
from freefall.safety.gate import SafetyGate


@pytest.mark.parametrize("said", ["read it back", "Read my draft back.", "léelo", "¿Léemelo?"])
def test_a_whole_sentence_reads_the_draft_and_nothing_longer_does(said):
    assert instant.plan(instant.match(said), 400, 300) == ["readback"]


@pytest.mark.parametrize("said", ["read it back to Ana", "read it back and send it", "read the article", "léelo y envíalo"])
def test_more_than_the_sentence_is_for_claude(said):
    assert instant.match(said) is None


def judge(app, *els):
    t = table(*els)
    return SafetyGate().rule_check(parse_line("readback", elements=t), app=app, table=t)


def test_it_is_refused_before_a_password_app_or_a_secret_field_and_never_asks():
    assert "readback" not in MUTATING
    assert judge("1Password", el(1, "AXTextArea", "Notes")).action == "deny"
    assert judge("Mail", {**el(1, "AXSecureTextField", "Password"), "focused": True}).action == "deny"
    assert judge("Mail", {**el(1, "AXTextField", "Card number"), "focused": True}).action == "deny"
    assert judge("Mail", {**el(1, "AXTextArea", "Message"), "focused": True}) is None


def refuse_read(mac, error):
    """The Mac answers the `readback` line with `error`."""
    real = mac.send

    async def send(kind, **data):
        if kind == "computer.command.results":
            line = next(e for e in reversed(mac.events) if e.kind == "computer.commands").data["cmds"][0]["line"]
            if line == "readback":
                data["results"] = [dict(r, ok=False, error=error) for r in data["results"]]
        return await real(kind, **data)

    mac.send = send


@pytest.mark.parametrize(("error", "asked"), [("readback_no_text: nothing to read aloud here", True), ("readback_refused: a password app is in front", False)])
def test_no_draft_goes_to_claude_and_a_refusal_never_does(monkeypatch, error, asked):
    claude = Spy(delay_s=0.05)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            refuse_read(mac, error)
            start = mac.mark()
            await say(mac, "u1", "read it back", final=True)
            await wait_until(lambda: mac.lines(start) == ["readback"], what="the read-back line")
            await asyncio.sleep(QUIET_FOR)
            assert bool(claude.seen) is asked
            assert not asked or "readback" in claude.seen[0]

    asyncio.run(run())
