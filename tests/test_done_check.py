"""step_done answered from the element list after the step: a step that visibly did nothing is not done."""
import asyncio

from test_named_steps import el, make, tbl

from freefall.decide.local import LocalDecider
from freefall.types import Frame


def go(script, first, after=None, *, front=None, moved=True):
    """Run one turn with the local decider; `after` is the list the client sends once the step ran."""
    brain, sink, store = make(script, first, verify_done=True, max_turns=1)
    brain.decider = LocalDecider()
    brain.ring.latest()[-1].changed = moved
    if not moved:
        brain.ring.last_changed_t = None
    brain.frontmost_app = lambda: front
    if after is not None:
        sink.on_first = lambda: store.put(after)
    return asyncio.run(brain.run("do it")), brain


def test_a_step_that_visibly_did_nothing_is_not_done():
    button, field = el(1, "Reply", value="0"), el(2, "Name", role="AXTextField", value="old")
    first = tbl(button, field)
    result, brain = go("press #1\ndone\n", first, moved=False)  # pressed, nothing moved, nothing changed
    assert result.status == "unverified" and "did not change after press #1" in " ".join(brain.feedback)
    result, brain = go('type #2 "Jev"\ndone\n', first)  # the field still shows the old text
    assert result.status == "unverified" and "does not show the text typed" in " ".join(brain.feedback)
    result, brain = go('open "Mail"\ndone\n', first, front="Safari")
    assert result.status == "unverified" and '"Mail" is not in front' in " ".join(brain.feedback)


def test_a_step_that_worked_is_done():
    first = tbl(el(1, "Reply", value="0"), el(2, "Name", role="AXTextField", value="old"))
    result, _ = go("press #1\ndone\n", first, tbl(el(1, "Reply", value="1")), moved=False)  # the checkbox switched
    assert result.status == "done"
    result, _ = go('type #2 "Jev"\ndone\n', first, tbl(el(2, "Name", role="AXTextField", value="Jev")))
    assert result.status == "done"
    result, _ = go('open "Mail"\ndone\n', first, front="Mail")
    assert result.status == "done"


def test_unknown_is_done_at_once():
    first = tbl(el(1, "Reply"), el(2, "Reply"), el(3, "Name", role="AXTextField"))
    for line, table in (("press #1", first), ("press #3", tbl(el(3, "Name", role="AXTextField"), seq=0))):
        brain, _sink, _store = make(f"{line}\ndone\n", table, verify_done=True, max_turns=1)
        brain.decider = LocalDecider()
        brain.ring.latest()[-1].changed = False
        brain.ring.last_changed_t = None
        assert asyncio.run(brain.run("do it")).status == "done"


def test_a_press_that_moved_the_screen_long_ago_is_done():
    button = el(1, "Next")
    brain, sink, store = make("press #1\ndone\n", tbl(button), verify_done=True, max_turns=1)
    brain.decider = LocalDecider()

    def after():  # the press moved the screen, then 8 quiet frames pushed that frame out of the ring
        brain.ring.push(Frame(b"k", 400, 300, brain.clock.now(), changed=True), seq=2)
        for s in range(3, 11):
            brain.ring.push(Frame(b"k", 400, 300, brain.clock.now(), changed=False), seq=s)
        store.put(tbl(button, table="t2", seq=10))

    sink.on_first = after
    assert asyncio.run(brain.run("do it")).status == "done"


def test_an_empty_zip_code_field_after_typing_is_not_done():
    first = tbl(el(1, "Reply"), el(2, "Zip code", role="AXTextField", value=""))
    result, brain = go('type #2 "12345"\ndone\n', first)
    assert result.status == "unverified" and "does not show the text typed" in " ".join(brain.feedback)
    for kw in ({"title": "Line 1"}, {"title": "", "label": "Line 1"}, {"title": "", "placeholder": "Line 1"}):
        result, _ = go('type #2 "line 1"\ndone\n', tbl(el(2, role="AXTextField", **kw)))  # the field's own name is no token
        assert result.status == "unverified"


def test_a_to_field_that_turned_the_address_into_a_token_is_done():
    to = el(2, "To", role="AXTextField", value="", x=4, y=20, w=200, h=20)
    result, _ = go('type #2 "ana@example.com"\ndone\n', tbl(to), tbl(to, el(3, "ana@example.com", x=10, y=22, w=80, h=12)))
    assert result.status == "done"


def test_a_refused_done_on_the_last_turn_says_why():
    first = tbl(el(1, "Reply"), el(2, "Name", role="AXTextField", value="old"))
    result, _ = go('type #2 "Jev"\ndone\n', first)  # the field still shows the old text, and no turn is left
    assert "does not show the text typed" in result.error and "latest screenshot" not in result.error


def test_done_accepted_after_opening_a_site():
    first = tbl(el(1, "Reply"))
    for url, front in (("https://www.bloomberg.com", "Safari"), ("https://www.google.com/search?q=cats", "Google Chrome")):
        result, _ = go(f'open "{url}"\ndone\n', first, front=front)
        assert result.status == "done"


def test_done_accepted_after_opening_a_site_with_a_path():
    result, _ = go('open "https://apple.com/mac"\ndone\n', tbl(el(1, "Reply")), front="Safari")
    assert result.status == "done"


def test_done_still_refused_when_the_opened_app_is_not_in_front():
    first = tbl(el(1, "Reply"))
    result, brain = go('open "Mail"\ndone\n', first, front="Safari")  # an app name is not a site
    assert result.status == "unverified" and '"Mail" is not in front' in " ".join(brain.feedback)
    result, brain = go('open "https://www.bloomberg.com"\ndone\n', first, front="Finder")  # no browser in front
    assert result.status == "unverified" and "is not in front" in " ".join(brain.feedback)
