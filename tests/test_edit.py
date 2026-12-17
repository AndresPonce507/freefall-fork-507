"""Edit by voice: the Mac changes a word, scratches the last typed piece or retypes it, and hands Claude what it could not do."""
import asyncio

from instant_client import running_brain, use_claude, wait_until
from test_listen import QUIET_FOR, Spy, say

from freefall import instant
from freefall.commands import parse_line
from freefall.safety.vaults import vault_verdict


def refuse_select(mac):
    """The field's app ignores the selection (a Chromium editor): the Mac says so."""
    real = mac.send

    async def send(kind, **data):
        if kind == "computer.command.results":
            line = next(e for e in reversed(mac.events) if e.kind == "computer.commands").data["cmds"][0]["line"]
            if line.startswith("select "):
                data["results"] = [dict(r, ok=False, error="select_failed: the app ignored the selection") for r in data["results"]]
        return await real(kind, **data)

    mac.send = send


def test_change_x_to_y_swaps_the_word_on_the_mac(monkeypatch):
    claude = Spy(delay_s=0.05)
    use_claude(monkeypatch, claude)
    assert instant.match("change the volume to 50") is None and instant.match("change my password to hunter2") is None  # a task, not a word

    async def run():
        async with running_brain() as mac:
            start = mac.mark()
            await say(mac, "u1", "change Tuesday to Wednesday", final=True)
            await wait_until(lambda: len(mac.lines(start)) == 2, what="the select and the type")
            assert mac.lines(start) == ['select "Tuesday"', 'type "Wednesday"']
            await asyncio.sleep(QUIET_FOR)
            assert not claude.seen

    asyncio.run(run())


def test_a_field_that_ignores_the_selection_goes_to_claude_without_typing(monkeypatch):
    claude = Spy(delay_s=0.05)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            refuse_select(mac)
            start = mac.mark()
            await say(mac, "u1", "change Tuesday to Wednesday", final=True)
            await wait_until(lambda: claude.seen, what="Claude to be asked")
            assert mac.lines(start) == ['select "Tuesday"']  # nothing was typed over a word it could not pick
            assert 'select "Tuesday"' in claude.seen[0] and "change Tuesday to Wednesday" in claude.seen[0]

    asyncio.run(run())


def test_scratch_that_deletes_only_the_last_piece_and_only_right_after_it(monkeypatch):
    claude = Spy(delay_s=0.05)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            await say(mac, "u1", "type see you Thursday", final=True)
            await wait_until(lambda: 'type "see you Thursday"' in mac.lines(), what="the piece typed")
            await mac.wait_for("task.updated", since=0, where=lambda d: d.get("state") == "done", what="the typing to end")
            start = mac.mark()
            await say(mac, "u2", "scratch that", final=True)
            await wait_until(lambda: len(mac.lines(start)) == 2, what="the select and the delete")
            assert mac.lines(start) == ['select last "see you Thursday"', "press delete"]
            await asyncio.sleep(QUIET_FOR)
            assert not claude.seen
            await say(mac, "u3", "type hello", final=True)  # another piece, then he scrolls: the piece is no longer the last thing done
            await wait_until(lambda: 'type "hello"' in mac.lines(start), what="the second piece typed", within=6.0)
            await say(mac, "u4", "scroll down", final=True)
            await wait_until(lambda: any(x.startswith("scroll") for x in mac.lines(start)), what="the scroll", within=6.0)
            scrolled = next(i for i, e in enumerate(mac.events) if e.kind == "computer.commands" and e.data["cmds"][0]["line"].startswith("scroll"))
            await mac.wait_for("computer.label.updated", since=scrolled, where=lambda d: d.get("label") == "Listening", what="the scroll to be done", within=6.0)
            start = mac.mark()
            await say(mac, "u5", "scratch that", final=True)
            await wait_until(lambda: claude.seen, what="Claude, since the Mac does not know what to delete", within=6.0)
            assert not any(x.startswith("select") for x in mac.lines(start))

    asyncio.run(run())


def test_i_meant_saturday_retypes_the_piece(monkeypatch):
    claude = Spy(delay_s=0.05)
    use_claude(monkeypatch, claude)

    async def run():
        async with running_brain() as mac:
            await say(mac, "u1", "type meet me Tuesday", final=True)
            await wait_until(lambda: 'type "meet me Tuesday"' in mac.lines(), what="the piece typed")
            await mac.wait_for("task.updated", since=0, where=lambda d: d.get("state") == "done", what="the typing to end")
            start = mac.mark()
            await say(mac, "u2", "no I meant Saturday", final=True)
            await wait_until(lambda: len(mac.lines(start)) == 2, what="the select and the new piece")
            assert mac.lines(start) == ['select last "meet me Tuesday"', 'type "meet me Saturday"']
            await asyncio.sleep(QUIET_FOR)
            assert not claude.seen

    asyncio.run(run())


def test_i_meant_that_differs_only_by_case_is_not_typed_twice():
    from freefall import edit

    typed = [(100.0, "type", 'type "see you at the cafe"')]
    assert edit.fix("no I meant Cafe", typed, 101.0) is None  # only the case differs: nothing to retype
    assert edit.fix("no I meant Saturday", [(100.0, "type", 'type "meet me Tuesday"')], 101.0) is not None


def test_select_is_refused_while_a_password_app_is_in_front():
    assert vault_verdict(parse_line('select "Tuesday"'), "1Password").action == "deny"
    assert vault_verdict(parse_line('select "Tuesday"'), "Notes") is None
