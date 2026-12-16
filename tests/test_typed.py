"""Typed lines: the field is checked after the typing, and a name two people fit is never picked blind."""
import asyncio

from test_named_steps import el, make, tbl

from freefall.act.events import HeldState
from freefall.act.executor import ExecResult
from freefall.brain.done import visibly_nothing
from freefall.commands import parse_line
from freefall.providers.fake import FakeProvider
from freefall.safety.killswitch import KillSwitch

TO = {"role": "AXTextField", "title": "To"}


class Sink:
    """The client: records each line; a `type` answers with the field it went into and, if told, a new list."""

    def __init__(self, store=None, after=None, exact="yes", posted=0.0):
        self.held, self.killswitch, self.cmds = HeldState(), KillSwitch(), []
        self.store, self.after, self.exact, self.posted = store, after, exact, posted

    async def execute(self, cmd, frame):
        self.cmds.append(cmd)
        if cmd.verb == "type" and self.after:
            self.store.put(self.after)
        if self.posted is None:
            return ExecResult(cmd, error="no_target_app")
        return ExecResult(cmd, posted_t=self.posted, typed_into={**TO, "exact": self.exact} if cmd.verb == "type" else None)

    def release_all(self):
        return []


def play(script, first, sink, turns=2):
    provider = FakeProvider(script=script)
    brain, _, store = make(None, first, sink=sink, provider=provider, max_turns=turns)
    sink.store = store
    asyncio.run(brain.run("mail ana"))
    return brain, provider


def ran(sink):
    return [c.raw for c in sink.cmds if c.verb != "done"]


def told(provider):
    return provider.calls[1]["messages"][1].content


ANAS = tbl(el(1, "To", "AXTextField"), el(2, "Ana Ruiz <ana@x.com>", "AXRow"), el(3, "Ana Gomez <ag@x.com>", "AXRow"), table="t2", seq=2)
ONE = tbl(el(1, "To", "AXTextField"), el(2, "Ana Ruiz <ana@x.com>", "AXRow"), table="t2", seq=2)


def test_tab_after_a_name_two_people_fit_does_not_run_and_claude_gets_both_names():
    first = tbl(el(1, "To", "AXTextField"))
    sink = Sink(after=ANAS)
    _, provider = play(['type "ana"\npress tab\n', "done\n"], first, sink)
    assert ran(sink) == ['type "ana"'] and "Ana Ruiz" in told(provider) and "Ana Gomez" in told(provider)
    one = Sink(after=ONE)  # one match runs as before
    play(['type "ana"\npress tab\n', "done\n"], first, one)
    assert ran(one) == ['type "ana"', "press tab"]


def test_a_field_that_does_not_hold_what_was_typed_ends_the_turn_and_claude_is_told():
    first = tbl(el(1, "Message", "AXTextArea"))
    sink = Sink(exact="no")
    _, provider = play(['type "teh"\npress return\n', "done\n"], first, sink)
    assert ran(sink) == ['type "teh"'] and "does not hold exactly" in told(provider)


def test_a_step_that_failed_before_it_posted_is_not_booked_as_run():
    sink = Sink(posted=None)
    brain, _ = play(['type "hi"\n', "done\n"], tbl(el(1, "To", "AXTextField")), sink, turns=1)
    assert brain._ran == 0 and brain._last_cmd is None and not brain._turn_mutated


def test_typing_into_the_wrong_place_is_seen_and_type_then_return_is_never_refused():
    typed, nothing = parse_line('type "hello"'), tbl(el(1, "Message", "AXTextArea", value="other words"))
    into = {"role": "AXTextArea", "title": "Message"}
    assert "does not show the text" in visibly_nothing(typed, nothing, False, into)
    assert visibly_nothing(typed, nothing, False, {**into, "exact": "yes"}) is None  # the field was read right after the typing
    assert visibly_nothing(parse_line('type "hello\\n"'), nothing, False, into) is None
