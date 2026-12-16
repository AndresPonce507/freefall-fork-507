"""His answer to a question, and an add-on to a running task, stay with that task."""
import asyncio

from test_brain import make

from freefall.decide.fake import FakeDecider
from freefall.server import joins, listen, resume


def request(status: str, ended: float | None) -> listen.Request:
    return listen.Request("email Ana the report", (), None, 0.0, ended, status)


def test_an_answer_long_after_the_question_joins_it():
    asked = request("asked", 1.0)
    assert joins.joined(asked, "the first one", 11.0, False, listen.JOIN_S) is asked
    assert joins.joined(asked, "Maria Lopez", 25.0, False, listen.JOIN_S) is asked


def test_a_command_after_a_question_starts_fresh():
    assert joins.joined(request("asked", 1.0), "open Safari", 11.0, False, listen.JOIN_S) is None


def test_an_add_on_joins_the_running_task_at_any_time():
    running = request("", None)
    assert joins.joined(running, "and cc Bob", 10.0, True, listen.JOIN_S) is running


def test_a_turn_that_acts_then_asks_hands_over():
    brain, provider, _, _ = make(['click 10 10\nsay "Which Ana?"\n'], decider=FakeDecider({"risk": 0, "step_done": 0.1}), max_turns=6,
                                 dry_run=False, app_response_timeout_s=0.01)
    result = asyncio.run(brain.run("email Ana"))
    assert result.status == "asked" and result.summary == "Which Ana?" and len(provider.calls) == 1


def test_other_ways_of_saying_continue_resume():
    assert {resume.kind(t) for t in ("okay continue", "please resume", "reanuda", "ok resume")} == {"go on"}
    assert resume.kind("go ahead") is None and resume.kind("proceed") is None


def test_a_background_turn_cut_short_by_a_refusal_goes_on_instead_of_asking():
    scripts = ['press cmd+space\ntype "Notes"\npress return\nsay "Opening Notes"\n', 'open "Notes"\ndone "ok"\n']
    brain, _, _, _ = make(scripts, background=True, app_response_timeout_s=0.05, early_done_threshold=None)
    brain.cfg.dry_run = False
    brain.frontmost_app = lambda: "Notes"
    assert asyncio.run(brain.run("open Notes")).status == "done"
