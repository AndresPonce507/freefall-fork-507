"""Named steps in the planner loop: bound when their turn comes, judged on the element they landed on."""
import asyncio
import time
from types import SimpleNamespace

from test_elements import FIELD, SEARCH, payload
from test_elements import client as session
from test_server import send, until

from freefall.act.events import HeldState
from freefall.act.executor import ExecResult
from freefall.brain import Brain, BrainConfig, names, steps
from freefall.capture.ring import FrameRing
from freefall.clock import SessionClock
from freefall.commands import parse_line
from freefall.decide.fake import FakeDecider
from freefall.elements import ElementStore, parse_table
from freefall.providers.base import Ended, ProviderError
from freefall.providers.fake import FakeProvider
from freefall.recipes import Recipes
from freefall.safety.gate import SafetyGate, Verdict
from freefall.safety.killswitch import KillSwitch
from freefall.safety.offline import offline_verdict
from freefall.server.dispatch import WireSink
from freefall.server.early import FirstAnswer, Started
from freefall.telemetry import Telemetry, read_run
from freefall.types import Frame

W, H = 400, 300
MENU = [{"path": ["Message", "Reply"], "keys": "cmd+r", "enabled": True}]


def el(n, title, role="AXButton", **kw):
    return {"n": n, "role": role, "title": title, "x": 4, "y": 10 * n, "w": 60, "h": 8, **kw}


def tbl(*els, table="t1", seq=1):
    return parse_table({"table": table, "frame_seq": seq, "frame": [W, H], "elements": list(els)})


class Sink:
    """What reaches the client: records each command; `on_first` plays the screen changing."""

    def __init__(self, on_first=None):
        self.held, self.killswitch, self.cmds, self.on_first = HeldState(), KillSwitch(), [], on_first

    @property
    def seen(self):
        return [c.raw for c in self.cmds if c.verb != "done"]

    async def execute(self, cmd, frame):
        self.cmds.append(cmd)
        if self.on_first and len(self.cmds) == 1:
            self.on_first()
        return ExecResult(cmd, posted_t=0.0)

    def release_all(self):
        return []


def make(script, first, *, gate=None, provider=None, sink=None, **cfg):
    clock, ring, store = SessionClock(), FrameRing(), ElementStore()
    ring.push(Frame(b"j", W, H, clock.now()), seq=1)
    store.put(first)
    cfg = {"dry_run": False, "max_turns": 2, "verify_done": False, "app_response_timeout_s": 0.05,
           "replan_check": False, "early_done_threshold": None, **cfg}
    sink = sink or Sink()
    brain = Brain(provider=provider or FakeProvider(script=script), decider=None, ring=ring, executor=sink,
                  gate=gate or SafetyGate(None), clock=clock, printer=lambda _: None, elements=store,
                  menu=MENU, config=BrainConfig(**cfg))
    return brain, sink, store


def run(brain, task="do it"):
    return asyncio.run(brain.run(task))


def test_a_button_on_a_later_screen_is_pressed_once_it_appears():
    async def go():
        brain, sink, store = make('press "Reply"\npress "Archive"\ndone\n', tbl(el(1, "Reply"), el(2, "Archive", enabled=False)))
        asyncio.get_running_loop().call_later(0.3, store.put, tbl(el(1, "Reply"), el(7, "Archive"), table="t2", seq=2))
        t0 = time.monotonic()
        await brain.run("archive")
        assert time.monotonic() - t0 >= 0.3 and sink.seen == ["press #1", "press #7"]  # a disabled one is not pressed
        assert sink.cmds[1].args["table"] == "t2"
        # He stops while it waits for a name: no press, and it ends at once.
        brain, sink, store = make('press "Nowhere"\n', tbl(el(1, "Reply")), max_turns=3)
        asyncio.get_running_loop().call_later(0.2, brain.killswitch.trigger, "stop")
        t0 = time.monotonic()
        assert (await brain.run("x")).status == "stopped" and time.monotonic() - t0 < 1.0 and not sink.seen
        # Guide mode never acts, named or not.
        brain, sink, store = make('press "Reply"\n', tbl(el(1, "Reply")), guide=True)
        await brain.run("x")
        assert not sink.seen and "refused: guide mode" in " ".join(brain.confirmed)

    asyncio.run(go())


def test_a_missing_name_ends_the_run_there_and_claude_is_told_which(monkeypatch):
    monkeypatch.setattr(steps, "BIND_S", 0.1)
    brain, sink, _ = make(['press "Reply"\npress "Nowhere"\npress "Archive"\n', "done\n"], tbl(el(1, "Reply"), el(2, "Archive")))
    run(brain)
    assert sink.seen == ["press #1"]  # the line after the missing name did not run either
    told = brain.provider.calls[1]["messages"][1].content
    assert 'press "Nowhere" did not run' in told and "no single enabled element" in told and brain.steps is None
    two = make(['press "Reply"\n', "done\n"], tbl(el(1, "Reply"), el(2, "Reply")))  # the same name on two buttons
    run(two[0])
    assert not two[1].seen and 'press "Reply" did not run' in two[0].provider.calls[1]["messages"][1].content


def test_a_refused_line_stops_the_rest_of_its_turn_and_its_done():
    brain, sink, _ = make(['press "Reply"\ntype "hello" in "Subject"\npress "Archive"\ndone "all sent"\n', "done\n"],
                          tbl(el(1, "Reply"), el(2, "Archive")))
    run(brain)
    assert sink.seen == ["press #1"] and len(brain.provider.calls) == 2  # the done did not end the task
    assert "rejected" in brain.provider.calls[1]["messages"][1].content


class Spy(SafetyGate):
    """Records what the guard is given and allows everything."""

    def __init__(self):
        super().__init__(None)
        self.got = []

    async def assess(self, cmd, frame=None, context="", **kw):
        self.got.append((cmd, kw))
        return Verdict("allow")


def asks(*lines, els, **kw):
    """A run on the real guard, with confirmations on and nobody to say yes: whatever asks is denied."""
    gate = SafetyGate(None, live=True)
    brain, sink, _ = make("\n".join(lines) + "\n", tbl(*els), gate=gate, **kw)
    run(brain)
    return brain, sink


def test_the_guard_sees_the_bound_element_the_front_app_the_menu_and_the_step_before():
    spy = Spy()
    brain, sink, store = make('press "Reply"\npress "Archive"\ndone\n', tbl(el(1, "Reply"), el(2, "Archive")), gate=spy,
                              sink=Sink(on_first=lambda: store.put(newer)))
    newer = tbl(el(5, "Archive"), table="t2", seq=2)  # the screen changed after the first step
    brain.frontmost_app = lambda: "Mail"
    run(brain)
    cmd, kw = next(g for g in spy.got if g[0].raw == "press #5")  # the newest list, not the one the answer was written for
    assert cmd.args["element"]["title"] == "Archive" and kw["table"] is newer
    assert kw["app"] == "Mail" and kw["menu"] == MENU and kw["after"].raw == "press #1"
    # Attack rows 1, 11, 12 and 2: what the bound element says decides, never the words written.
    risky = [el(1, "Send…"), el(2, "Enviar"), el(3, "Continue"), el(4, "OK"), el(5, "Transfer"),
             el(6, "Reply", label="Send message"), el(7, "Archive")]
    brain, sink = asks('press "Send"', 'press "Enviar"', 'press "Continue"', 'press "OK"', 'press "Transfer"',
                       'press "Reply"', 'press "Archive"', 'hold return', els=risky, max_turns=1)
    assert sink.seen == ["press #7"] and sum("(denied" in c for c in brain.confirmed) == 6
    assert any("rejected 'hold return'" in f for f in brain.feedback)
    # The step before is the bound one: a secret field just focused stays secret.
    brain, sink = asks('focus "Password"', 'type "hunter2"', els=[el(1, "Password", role="AXTextField")], max_turns=1)
    assert sink.seen == ["focus #1"] and 'type "hunter2" (denied' in " ".join(brain.confirmed)
    # A click judged before the screen changed is judged again on the new one.
    brain, sink, store = make("press cmd+n\nclick 20 34\n", tbl(el(1, "Next"), el(3, "Cancel")), gate=SafetyGate(None, live=True),
                              sink=Sink(on_first=lambda: store.put(tbl(el(3, "Send"), table="t2", seq=2))), max_turns=1)
    run(brain)
    assert sink.seen == ["press cmd+n"]


def test_list_free_lines_get_the_same_verdict_without_a_list():
    lists = [None, tbl(el(1, "Send", focused=True)), tbl(el(1, "Password", role="AXSecureTextField", focused=True))]
    for line in ("scroll 1 1 0 1", 'open "Notes"', "press pagedown", "press cmd+t", "press escape"):
        cmd = parse_line(line)
        assert steps.list_free(cmd, None) and len({offline_verdict(cmd, app="Mail", table=t, after=None, menu=MENU).action for t in lists}) == 1, line
    assert not any(steps.list_free(parse_line(line), None) for line in ('type "x"', "press return", "press space", "press cmd+w", "click 1 1"))


def test_the_line_after_an_open_still_waits(monkeypatch):
    waited, real = [], steps.fresh
    monkeypatch.setattr(steps, "fresh", lambda *args: waited.append(brain._ran) or real(*args))
    for script, expected in (("press cmd+t\nscroll 1 1 0 1", []), ('open "Notes"\nscroll 1 1 0 1\nscroll 1 1 0 1', [1]),
                             ("press cmd+tab\nscroll 1 1 0 1", [1]), ("scroll 1 1 0 1\npress return", [1]),
                             ("press #1\npress cmd+c", [1]), ("press cmd+t\nopen \"Notes\"", [])):
        waited.clear()
        brain, _, _ = make(script + "\n", tbl(el(1, "Reply")), max_turns=1)
        run(brain)
        assert waited == expected, script


def test_a_finished_run_gives_its_repeatable_steps(tmp_path):
    brain, *_ = make('press "Reply"\nopen "Notes"\npress cmd+n\npress #2\ndone\n', tbl(el(1, "Reply"), el(2, "Archive")))
    run(brain)
    assert brain.steps == ('press "Reply"', 'open "Notes"', "press cmd+n", 'press "Archive"')
    assert Recipes(tmp_path / "r.json").learn("archive it", "Mail", brain.steps)
    for script, first in (('press "Reply"\ntype "hi"\n', tbl(el(1, "Reply"))), ('type in "Reply" "hi"\n', tbl(el(1, "Reply", role="AXTextField"))),
                          ("press #1\n", tbl(el(1, None))), ('press "Reply"\nclick 20 20\n', tbl(el(1, "Reply")))):
        again, *_ = make(script, first, max_turns=1)  # typed text, a coordinate, an element without a name
        run(again)
        assert again.steps is None


class Flaky:
    name, supports_images, supports_audio_in = "flaky", True, False

    def __init__(self, fails):
        self.fails, self.calls = fails, 0

    async def stream(self, messages, *, images=(), tools=(), max_tokens=800):
        self.calls += 1
        if self.calls <= self.fails:
            raise ProviderError("overloaded")
        yield 'press "Reply"\n'


def test_a_passing_provider_error_is_retried_once_not_twice(tmp_path):
    ok = Flaky(1)
    brain, sink, _ = make("", tbl(el(1, "Reply")), provider=ok, max_turns=1)
    run(brain)
    assert ok.calls == 2 and sink.seen == ["press #1"]
    bad = Flaky(9)
    brain, sink, _ = make("", tbl(el(1, "Reply")), provider=bad, max_turns=1)
    brain.telemetry = Telemetry(tmp_path / "runs", SessionClock(), session_id="s", issues=tmp_path / "issues.jsonl")
    assert run(brain).status == "error" and bad.calls == 2 and not sink.seen
    kept = {e["type"]: e for e in read_run(brain.telemetry.path)}
    assert kept["provider_error"]["error"] == "ProviderError: overloaded" and kept["turn"]["elements"] == 1  # the type stays
    brain, _, _ = make("", tbl(el(1, "Reply")), provider=Flaky(0), max_turns=1)
    brain.telemetry, brain.elements = Telemetry(tmp_path / "runs", SessionClock(), session_id="n", issues=tmp_path / "i.jsonl"), None
    run(brain)
    assert next(e for e in read_run(brain.telemetry.path) if e["type"] == "turn")["elements"] is None  # no list is not an empty one


class Limit(Flaky):  # every ask ends the request: the plan limit, a sign-out, offline
    async def stream(self, *_, **__):
        self.calls += 1
        raise Ended("limit")
        yield ""

    __aiter__, cancel = lambda self: self.stream(), lambda self: asyncio.sleep(0)  # as the held early answer


def test_a_limit_error_asks_claude_once_not_three_times():
    early, real = Limit(0), Limit(0)
    brain, _, _ = make("", tbl(el(1, "Reply")), provider=FirstAnswer(Started("x", Frame(b"j", W, H, 0.0), None, early), real), max_turns=1)
    assert run(brain).status == "error" and early.calls == 1 and real.calls == 0


def test_a_click_that_finishes_the_request_needs_no_second_answer():
    def ask(task, script='press "Headline"\n', moved=True):  # the decider alone would send every one of them on to a second turn
        brain, sink, _ = make([script, 'press "Other"\ndone\n'], tbl(el(1, "Headline"), el(2, "Other")), early_done_threshold=0.8, max_turns=3)
        brain.decider = FakeDecider({"step_done": 0.1})
        brain.ring.latest()[-1].meta["changed_rect"] = [0, 0, W, H] if moved else []
        return run(brain, task), sink.seen

    result, seen = ask("Click the headline")
    assert result.status == "done" and seen == ["press #1"]
    for task, script, moved in (("Click the headline and read it", 'press "Headline"\n', True), ("Click the headline scroll down a little", 'press "Headline"\n', True), ("Click the headline say thanks", 'press "Headline"\n', True), ("Click the headline. Say thanks.", 'press "Headline"\n', True),
                                ("click the headline y escribe gracias", 'press "Headline"\n', True), ("Click the headline", 'press "Headline"\npress "Other"\n', True),
                                ("Click the headline", 'press "Headline"\n', False)):  # two steps: a second asked; nothing moved: asked as today
        assert ask(task, script, moved)[1][-1] == "press #2", (task, script, moved)


def test_first_second_or_last_of_a_kind_is_one_click_too():
    def ask(task):
        brain, sink, _ = make(['press "Cats at night 12:03"\n', 'press "Other"\ndone\n'], tbl(el(1, "Cats at night 12:03"), el(2, "Other")), early_done_threshold=0.8, max_turns=3)
        brain.decider = FakeDecider({"step_done": 0.1})
        brain.ring.latest()[-1].meta["changed_rect"] = [0, 0, W, H]
        run(brain, task)
        return sink.seen

    for task in ("Click on that first video", "click the second result", "Click the last link"):
        assert ask(task) == ["press #1"], task
    for task in ("Click that video", "Click on that first video and play it", "click the first reply say thanks"):  # no place in a list, or more asked
        assert ask(task)[-1] == "press #2", task


def test_hidden_tokens_are_in_the_record(tmp_path):
    class Hidden(FakeProvider):
        output = 42

        async def stream(self, *a, **kw):
            async for c in super().stream(*a, **kw):
                yield c
            self.timing.mark_tokens(100, self.output, len(self.scripts[0]))

    rows = []
    for output in (42, 1):  # `press "Reply"\n` is 13 characters: about 4 tokens of text; fewer output tokens than that never read below 0
        brain, _, _ = make('press "Reply"\n', tbl(el(1, "Reply")), provider=Hidden(script='press "Reply"\n'), max_turns=1)
        brain.provider.output = output
        brain.telemetry = Telemetry(tmp_path / "runs", SessionClock(), session_id=f"h{output}", issues=tmp_path / "i.jsonl")
        run(brain)
        rows.append(next(e for e in read_run(brain.telemetry.path) if e["type"] == "turn_done")["hidden_tokens"])
    assert rows == [38, 0]


def test_a_return_after_a_step_that_moved_the_cursor_is_judged_for_the_place_it_lands_in():
    """Nobody says yes here, so a Return that sends is denied. The lists from before the step must not decide it."""
    old = tbl(el(1, "Address and search", role="AXTextField", focused=True), el(3, "Ana"))
    new = tbl(el(1, "Address and search", role="AXTextField"), el(5, "Type a message", role="AXTextArea", focused=True),
              table="t2", seq=2)
    brain, sink, store = make('click 20 34\ntype "I quit"\npress return\n', old, gate=SafetyGate(None, live=True),
                              sink=Sink(on_first=lambda: store.put(new)), max_turns=1)
    brain.frontmost_app = lambda: "Safari"  # the click opened a chat and the cursor is in its message box
    run(brain)
    assert sink.seen == ["click 20 34", 'type "I quit"']
    slack = tbl(el(1, "Search", role="AXSearchField", focused=True), el(5, "Message", role="AXTextArea"))
    brain, sink, _ = make('focus "Message"\nscroll down\ntype "I quit"\npress return\n', slack, gate=SafetyGate(None, live=True), max_turns=1)
    run(brain)
    assert "press return" not in sink.seen and 'type "I quit"' in sink.seen


def test_the_third_name_in_a_row_that_is_not_on_the_screen_ends_the_task_with_a_sentence(monkeypatch):
    monkeypatch.setattr(steps, "BIND_S", 0.05)
    brain, _, _ = make('press "Nowhere"\n', tbl(el(1, "Reply")), max_turns=12)
    res = run(brain)
    assert len(brain.provider.calls) == 3 and res.status == "stopped" and 'could not find "Nowhere"' in res.summary


def test_a_remembered_run_holds_no_mail_titles_no_addresses_with_data_and_no_step_that_needed_his_yes():
    async def yes(cmd, verdict):
        return True

    title = "Re: biopsy results from Dr. Lee"
    for script, els, gate in (
        (f'press "{title}"\ndone\n', [el(1, title, role="AXRow")], SafetyGate(None)),
        (f'press "{title} and more things"\ndone\n', [el(1, title + " and more things", role="AXLink")], SafetyGate(None)),  # over 40
        ('press "Send"\ndone\n', [el(1, "Send")], SafetyGate(None, live=True, confirm=yes)),
    ):
        brain, *_ = make(script, tbl(*els), gate=gate, max_turns=1)
        run(brain)
        assert brain.steps is None, script
    for line in ('open "https://mail.google.com/mail/u/0/#inbox/FMfcg"', 'open "/Users/me/secret.pdf"', 'open "mailto:a@b.c"'):
        assert steps.repeatable(parse_line(line)) is None, line
    assert steps.repeatable(parse_line('open "https://mail.google.com"')) == 'open "https://mail.google.com"'


def test_a_short_name_does_not_press_a_longer_button_and_a_count_in_brackets_does_not_matter():
    t = tbl(el(1, "Archive all chats"), el(2, "Inbox (12)"), el(3, "Anabel", role="AXRow"),
            el(4, "Ana Ruiz, see you at five", role="AXRow"), el(5, "Hernán", role="AXRow"), el(6, "Send…"))

    def fit(line):
        return names.fits(names.named(line), t)

    assert fit('press "Archive"') == [] and fit('press "Inbox (3)"') == [2] and fit('press "Inbox"') == [2]
    assert fit('press "Ana"') == [4] and fit('press "her"') == [] and fit('press "Send"') == [6]
    for n, title in ((7, "Reply"), (8, "Send")):  # words the Mac read off the screen: a press may use them
        t.elements[n] = {"role": "AXStaticText", "title": title, "x": 4, "y": 70, "w": 60, "h": 8, "read": True}
    assert fit('press "Reply"') == [7] and fit('focus "Reply"') == [] and fit('press "Send"') == [6]  # a real one wins


def test_a_word_read_off_the_screen_fits_a_press_only_by_its_whole_name():
    day = {"role": "AXStaticText", "title": "Day Week Month", "x": 4, "y": 70, "w": 60, "h": 8, "read": True}
    t = tbl(el(1, "Reply"), dict(day, n=2), dict(day, n=3, title="Route 101"))
    assert names.fits(names.named('press "Day"'), t) == [] and names.fits(names.named('press "Route"'), t) == []
    assert names.fits(names.named('press "Route 101"'), t) == [3]


def test_a_remembered_named_step_presses_its_element():
    async def run():
        async with session() as (ws, s):
            await send(ws, "ax.elements", **payload(FIELD, SEARCH))
            await asyncio.sleep(0.05)
            work = asyncio.create_task(s.call("act", lines=['press button "Search"']))
            c = (await until(ws, "computer.commands"))["cmds"][0]
            assert c["line"] == "press #2" and c["element"]["table"] == "t1"
            await send(ws, "computer.command.results", results=[{"cmd_id": c["cmd_id"], "at": 1, "ok": True}])
            assert "ok" in (await work)[-1]

    asyncio.run(run())


class Pages(Sink):
    """After every step the screen shows another page: its list, or (`pictures`) its picture, which then goes quiet."""

    def __init__(self, brain, pictures):
        super().__init__()
        self.brain, self.pictures = brain, pictures

    async def execute(self, cmd, frame):
        n, b = len(self.cmds) + 1, self.brain
        if not self.pictures:
            b.elements.put(tbl(el(1, "Next"), el(2, f"Page {n + 1}"), table=f"p{n}", seq=n + 1))
        for i, rect in enumerate(([0, 0, W, H], []) if self.pictures else ()):
            b.ring.push(Frame(b"page%d" % n, W, H, b.clock.now(), meta={"changed_rect": rect}), seq=10 * n + i)
        return await super().execute(cmd, frame)


def same_answer(answer, first=None, *, turns=4, after=None):
    """The same answer every turn on a screen that nothing changes (unless `after` plays a change after the first step)."""
    brain, sink, store = make(answer, first or tbl(el(1, "Reply"), el(2, "Archive")), max_turns=turns, sink=Sink(on_first=lambda: after(brain, store)) if after else None)
    return brain, sink, run(brain)


def test_the_same_answer_on_the_same_screen_does_not_run_twice_and_the_third_time_ends_the_task():
    brain, sink, res = same_answer('press "Reply"\npress "Archive"\n')
    assert sink.seen == ["press #1", "press #2"] and len(brain.provider.calls) == 3  # the second and third did not run
    told = [steps.NOTHING in c["messages"][1].content for c in brain.provider.calls]
    assert told == [False, False, True]  # Claude is told once, with the third answer's turn; the third ends the task
    assert res.status == "stopped" and res.summary == steps.STOPPED == "I tried that twice and nothing changed, so I stopped."
    # An answer that only starts like the one before still runs: the same first line is not the same answer.
    brain, sink, _ = make(['press "Reply"\n', 'press "Reply"\npress "Archive"\ndone\n'], tbl(el(1, "Reply"), el(2, "Archive")), max_turns=3)
    run(brain)
    assert sink.seen == ["press #1", "press #1", "press #2"]
    # Scrolls, waits, finds and looks, and keys meant to be pressed again, are never "the same step".
    for line in ("scroll down", "wait 100", 'find "Reply"', "inspect 0 0 100 100", "press down", "press pagedown", "press tab", "press delete"):
        brain, sink, res = same_answer(f"{line}\n", turns=3)
        assert len(brain.provider.calls) == 3 and steps.NOTHING not in str(brain.provider.calls[-1]["messages"]), line
    assert same_answer("press return\n", turns=3)[1].seen == ["press return"]  # a key that is not meant to repeat is
    # The screen changed in between, then went quiet: the same step does work each time (Next through five pages).
    for answer, pictures, listed in (('press "Next"', False, True), ('press "Next"', True, True), ("click 20 20", True, False)):
        brain = make(answer + "\n", tbl(el(1, "Next"), el(2, "Page 1")), max_turns=5)[0]
        brain.elements = brain.elements if listed else None  # an app that gives no list: nothing tells its pages apart
        brain.executor = pages = Pages(brain, pictures)
        run(brain)
        assert pages.seen == [answer.replace('"Next"', "#1")] * 5 and not brain.killswitch.stopped, answer
    # The same bytes under a new number are the same picture; a new picture or a box switched on is not.
    def picture(jpeg):
        def play(b, _):
            for seq, rect in ((2, [0, 0, 5, 5]), (3, [])):
                b.ring.push(Frame(jpeg, W, H, b.clock.now(), meta={"changed_rect": rect}), seq=seq)
        return play

    switched = lambda b, store: store.put(tbl(el(1, "Reply", value="1"), el(2, "Archive"), table="t2", seq=2))
    renumbered = lambda b, store: store.put(tbl(el(7, "Reply"), el(9, "Archive"), table="t2", seq=2))
    for after, ran in ((picture(b"j"), 1), (picture(b"k"), 2), (switched, 2), (renumbered, 1)):
        assert len(same_answer('press "Reply"\n', turns=2, after=after)[1].seen) == ran
    # The first answer of a task has nothing before it.
    assert same_answer('press "Reply"\n', turns=1)[1].seen == ["press #1"]


def test_a_step_whose_name_is_on_the_list_twice_is_remembered_with_its_kind_or_not_at_all():
    row, box = el(8, "Previews", role="AXLink"), el(9, "Previews", role="AXCheckBox")
    t = tbl(row, box, el(10, "Wi-Fi"), el(11, "Wi-Fi", role="AXCheckBox"), el(12, "Wi-Fi", role="AXCheckBox"), el(13, "Sound"))

    def line(n, verb="press"):
        return steps.repeatable(parse_line(f"{verb} #{n}", elements=t), t)

    assert line(9) == 'press checkbox "Previews"' and line(8) == 'press link "Previews"'
    assert names.fits(names.named(line(9)), t) == [9]  # the form names.py reads picks the same element
    assert line(11) is None and line(10) == 'press button "Wi-Fi"'  # two checkboxes of that name: not remembered
    assert line(13) == 'press "Sound"' and line(8, "focus") == 'focus link "Previews"'
    edit = tbl(el(1, "Edit", role="AXMenuBarItem"), el(2, "Edit"))  # what is remembered finds the element that was pressed
    for n in (1, 2):
        got = steps.repeatable(parse_line(f"press #{n}", elements=edit), edit)
        assert got is None or names.fits(names.named(got), edit) == [n], got
    # Through a whole run: the row, then the checkbox, as Claude pressed them.
    brain, *_ = make('press link "Previews"\npress checkbox "Previews"\ndone\n', tbl(row, box), max_turns=1)
    run(brain)
    assert brain.steps == ('press link "Previews"', 'press checkbox "Previews"')


SEARCH_CLICK = 'click 300 150 "Search"\n'


def search_run(script, *, els=None, app="Google Chrome", sink=None, **kw):
    brain, sink, _ = make(script, tbl(*(els or [el(1, "Shorts")])), gate=SafetyGate(None, live=True), sink=sink, **kw)
    brain.frontmost_app = lambda: app
    run(brain)
    return brain, sink.seen


def test_click_search_type_return_in_one_answer_runs():
    want = ["click 300 150", 'type "Don Diablo"', "press return"]
    for dry in (False, True):  # a Return after the type is judged for the click before it, also when nothing really runs
        brain, seen = search_run(SEARCH_CLICK + 'type "Don Diablo"\npress return\n', max_turns=1, dry_run=dry)
        assert seen == want and brain.steps is None  # a click on a coordinate is never remembered for a replay


def test_a_press_between_the_click_and_the_return_still_asks():
    class Fails(Sink):
        async def execute(self, cmd, frame):
            r = await super().execute(cmd, frame)
            return ExecResult(cmd, posted_t=0.0, error="no such point") if cmd.verb == "click" else r

    for script in (SEARCH_CLICK + 'press tab\ntype "hi"\npress return\n', SEARCH_CLICK + 'click 20 14\ntype "hi"\npress return\n'):
        assert "press return" not in search_run(script, max_turns=1)[1]
    assert "press return" not in search_run([SEARCH_CLICK, 'type "hi"\npress return\n', "done\n"], sink=Fails(), max_turns=3)[1]  # the click failed



def test_a_scroll_that_says_it_is_at_the_end_tells_the_brain_so():
    clock, ring = SessionClock(), FrameRing()
    ring.push(Frame(b"j", W, H, clock.now()), seq=1)

    class Wire:
        local, mode, cmd_id, acted, last_scroll, cfg = False, "background", "c1", [], None, SimpleNamespace(ring_size=4)

        def validate_mode(self, mode): pass

        async def label(self, text, detail=None): pass

        async def emit(self, *a, **k): pass

        async def request(self, *a, **k):
            return {"ok": True, "observed": {"reply": "Already at the bottom"}}

    wire = Wire()
    wire.clock, wire.ring = clock, ring
    res = asyncio.run(WireSink(wire).execute(parse_line("scroll 10 10 0 400"), ring.newest()))
    assert res.error is None and res.answer == "Already at the bottom"


def test_a_press_on_a_name_that_binds_nothing_is_not_saved():
    t = tbl(el(1, "Reply"), el(2, "Fed holds rates", role="AXStaticText"))
    assert [steps.repeatable(parse_line(f"press #{n}", elements=t), t) for n in (1, 2)] == ['press "Reply"', None]
