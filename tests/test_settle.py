import asyncio
from io import BytesIO

from PIL import Image
from test_brain import make

from freefall.brain import settle
from freefall.commands import parse_line
from freefall.elements import ElementStore, parse_table
from freefall.types import Frame

SAME, DIFF = {"changed_rect": []}, {"changed_rect": [0, 0, 50, 50]}


def f(t, meta, changed=True):
    return Frame(b"", 100, 100, t, changed=changed, meta=dict(meta))


def done(frames, now, **kw):
    return settle.is_settled(frames, 0.0, now, **kw)


def test_an_unchanged_frame_200_ms_after_the_action_ends_the_wait():
    assert not done([f(0.15, SAME)], 0.15)
    assert done([f(0.25, SAME)], 0.25)
    assert not done([f(0.25, {}, changed=False)], 0.5)  # no changed_rect yet: not known unchanged


def test_a_changed_frame_ends_the_wait_120_ms_after_the_last_change():
    frames = [f(0.05, DIFF), f(0.10, DIFF)]
    assert not done(frames, 0.2)
    assert done(frames, 0.23)
    loading = [f(0.1 * i, DIFF) for i in range(1, 7)]  # still changing at 0.6 s: no busy cap
    assert not done(loading, 0.6) and done(loading, 0.73)


def test_open_waits_for_the_later_frame():
    early, late = f(0.25, SAME), f(0.65, SAME)
    assert done([early], 0.3) and not done([early], 0.3, unchanged_after=settle.OPEN_UNCHANGED_AFTER_S)
    assert done([early, late], 0.65, unchanged_after=settle.OPEN_UNCHANGED_AFTER_S)


def gap(script):
    brain, *_ = make(script, max_turns=1, dry_run=False, app_response_timeout_s=0.2, verify_done=False)
    t = asyncio.run(brain.run("t")).timings
    return t[1].dispatched_t - t[0].dispatched_t


def test_two_lines_in_one_answer_wait_in_between_after_open_and_not_after_type():
    assert settle.pauses(parse_line('open "Notes"')) and settle.pauses(parse_line("press cmd+n"))
    assert not settle.pauses(parse_line('type "hi"')) and settle.pauses(parse_line('type "hi\\n"'))
    assert gap('open "Notes"\ntype "hi"\n') >= 0.19 and gap('type "a\\n"\ntype "b"\n') >= 0.19
    assert gap('type "a"\ntype "b"\n') < 0.1


def jpeg():
    out = BytesIO()
    Image.new("RGB", (1280, 831), "white").save(out, "JPEG")
    return out.getvalue()


def test_no_image_goes_out_with_a_good_element_list_and_one_does_after_inspect():
    els = [{"n": i, "role": "AXButton", "title": f"Item {i}", "x": 10 * i, "y": 100 * i, "w": 8, "h": 8} for i in range(1, 9)]
    brain, provider, *_ = make(["inspect 0 0 640 400\n", "wait 10\n", 'done "x"\n'])
    brain.ring.latest()[0].jpeg = jpeg()
    brain.elements = ElementStore()
    brain.elements.put(parse_table({"table": "t1", "frame_seq": 1, "frame": [1280, 831], "elements": els}))
    asyncio.run(brain.run("t"))
    assert [c["images"] for c in provider.calls] == [0, 2, 0]
    assert "No screenshot is attached" in provider.calls[0]["messages"][1].content
    table, ring_frame = brain.elements.latest, brain.ring.latest()[0]
    assert settle.wants_image(table, ring_frame, guide=True, look=False)
    assert settle.wants_image(None, ring_frame, guide=False, look=False)
    table.elements.pop(1)
    assert settle.wants_image(table, ring_frame, guide=False, look=False)
    later = Frame(b"", 1280, 831, 0.0, seq=table.frame_seq + 1)
    raw = {"table": "t1", "frame_seq": 1, "frame": [1280, 831]}
    full = parse_table({**raw, "elements": els})
    assert settle.wants_image(full, later, guide=False, look=False)  # the list is older than the frame
    toolbar = [{**el, "y": 10 + n, "n": n} for n, el in enumerate(els, 1)]  # all in the top 80 px
    assert settle.wants_image(parse_table({**raw, "elements": toolbar}), ring_frame, guide=False, look=False)
