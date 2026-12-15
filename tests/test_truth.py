from pathlib import Path
from types import SimpleNamespace

from test_issues import listed

from freefall import issues
from freefall.issues_cli import watch
from freefall.telemetry import Telemetry
from freefall.types import Frame

JPEG = b"\xff\xd8made-up frame\xff\xd9"
NOW = [100.0]
PAGE, MENU, CORNER = [0, 100, 1280, 700], [0, 0, 1280, 20], [1000, 700, 100, 60]  # most of the screen; the menu bar's clock; a video playing in a corner
SCROLL = "scroll 640 400 0 400"


class Mac:
    """A session on a made-up screen. A request says which box of it changes, and between which seconds after it began."""

    def __init__(self, tmp_path, monkeypatch):
        monkeypatch.setattr(issues.time, "monotonic", lambda: NOW[0])
        monkeypatch.setattr(issues, "_typed_at", -1e9)
        monkeypatch.setattr(issues, "_secret", False)
        self.tele = Telemetry(tmp_path / "runs", SimpleNamespace(now=lambda: NOW[0]), session_id="s_1", screen=lambda: Frame(JPEG, 1, 1, NOW[0]))
        self.busy: list[tuple[float, float, list]] = []
        self.stalled = False  # the capture sends no frames
        self.still = False  # the capture sends its follow-up frames after a step, then goes quiet
        self.acted = -1e9

    def wait(self, secs):  # a frame every half second, each saying what changed in it
        for _ in range(int(secs * 2)):
            NOW[0] += 0.5
            rects = [r for a, b, r in self.busy if a < NOW[0] <= b]
            if not (self.stalled or self.still and NOW[0] > self.acted + 0.6):
                self.tele.frame(Frame(JPEG, 1280, 800, NOW[0], changed=bool(rects), meta={"changed_rect": rects[0] if rects else [], "changed_rects": rects}))

    def begin(self, gap, moves, **start):
        self.wait(gap)
        self.busy += [(NOW[0] + a, NOW[0] + b, box) for box, a, b in moves]
        self.tele.event("task_start", task_id="1", mode=start.pop("mode", "background"), **start)

    def run(self, lines, observed):  # the step lines, as the session logs them once they ran
        sent = self.acted = NOW[0] + 1.5
        self.wait(3)
        for i, line in enumerate(lines, 1):
            seen = any(a < sent + 1.5 and b > sent for a, b, _ in self.busy)
            self.tele.event("timing", turn=1, index=i, command=line, dispatched_t=sent, app_response_t=sent + 0.5 if seen else None, extra={"verdict": "allow", **observed})

    def ask(self, words, lines=(SCROLL,), *, moves=(), mode="background", status="done", summary="Scrolled.", gap=40, observed=None):
        self.begin(gap, moves, mode=mode)
        self.tele.event("turn", turn=1, context=f"Task: {words}\nFront app: Safari", elements=5)
        self.run(lines, observed or {})
        self.tele.event("run_done", status=status, summary=summary, turns=1, commands=len(lines), error=None)

    def instant(self, kind, lines=(SCROLL,), *, moves=(), gap=40):
        self.begin(gap, moves, instant=kind)
        self.run(lines, {})


def found(capsys, kind):
    return [p for p in listed(capsys) if p["kind"] == kind]


def test_done_with_an_unchanged_screen_is_a_problem(tmp_path, monkeypatch, capsys):
    mac = Mac(tmp_path, monkeypatch)
    for _ in range(4):  # today's case: "Scrolled", four times, and the page never moved
        mac.ask("Scroll down")
    mac.instant("scroll")  # a local command: judged from its own step
    mac.ask("Scroll up", moves=[(CORNER, 0, 20)])  # a video playing is not a scroll
    mac.ask("Click it", ("click 600 400",), moves=[(MENU, 0, 20), ([300, 300, 2, 18], 0, 20)])  # nor is a clock, or a blinking cursor
    mac.ask("Scroll down", status="stopped", summary="Esc pressed twice", gap=10)  # he pressed Esc 1.5 s after a step that did nothing
    mac.wait(10)
    scroll, click = found(capsys, "nothing_changed")
    assert scroll["why"] == "said done, but the screen did not change after: scroll" and scroll["count"] == 6
    assert click["why"].endswith("after: click") and [p["why"][:12] for p in found(capsys, "he_took_over")] == ["he took over"]
    last = scroll["occurrences"][0]
    assert last["sent"] == [{"line": SCROLL, "sent": "background", "replied": False}] and last["took"] == 3.0
    issues._pool.submit(int).result()
    assert Path(last["screen"]).read_bytes() == JPEG and Path(last["before"]).read_bytes() == JPEG


def test_a_step_that_changed_the_screen_or_cannot_be_seen_is_not(tmp_path, monkeypatch, capsys):
    mac = Mac(tmp_path, monkeypatch)
    mac.ask("Open the first link", ("click 600 300",), moves=[(PAGE, 4, 5)])  # the page loaded 3 s after the click
    mac.ask("Tick the box", ("click 300 300",), moves=[([290, 290, 20, 20], 1, 2)])  # a checkbox is a tiny part of the screen
    mac.ask("Copy it", ("press cmd+c",), moves=[(MENU, 0, 20)])  # a copy shows nothing, and a clock is not it
    mac.ask("Save it", ("press cmd+s",), gap=8)  # nor does a save, or a key that plays music in the background
    mac.ask("go back", ("click 20 60",), moves=[(PAGE, 2, 3)], gap=8)  # back to the page before: a request, not a correction
    mac.ask("Scroll down", mode="dry-run")  # nothing is sent in dry-run
    mac.ask("Open the menu", ("click 40 40", "press escape"), moves=[(PAGE, 2, 2.5)])  # a menu opened and closed
    mac.ask("Scroll down", moves=[(PAGE, 2, 3)])
    end = {"moved": "no", "reply": "Already at the bottom"}  # the app looked at the page itself
    mac.ask("Scroll down", gap=10, observed=end)
    mac.ask("Scroll down", gap=10, observed=end)  # and asking again at the end of the page is no news
    mac.ask("Scroll down", gap=10, observed={"moved": "yes"})  # the app saw it move; a still frame is not the last word
    mac.stalled = True
    mac.ask("Click it", ("click 600 400",))  # the capture stopped: nobody knows
    mac.stalled = False
    mac.wait(10)
    assert listed(capsys) == []


def test_scrolls_that_did_nothing_on_a_still_screen_are_listed(tmp_path, monkeypatch, capsys):
    mac = Mac(tmp_path, monkeypatch)
    mac.still = True  # four "Scrolled": two follow-up frames each, then the capture is quiet
    for _ in range(4):
        mac.ask("Scroll down", observed={"moved": "unchecked"})
    mac.wait(8)
    mac.still = False
    mac.wait(0.5)  # the next frame comes long after: it is the last word on the fourth
    [scroll] = found(capsys, "nothing_changed")
    assert scroll["why"].endswith("after: scroll") and scroll["count"] == 4


def test_an_instant_command_that_did_nothing_is_listed(tmp_path, monkeypatch, capsys):
    mac = Mac(tmp_path, monkeypatch)
    mac.instant("click", ("click 600 400",))
    mac.instant("click", ("click 600 400",), moves=[(PAGE, 2, 3)])  # this one did something
    mac.instant("press", ("press #3", 'type "hunter2 is the word"'))  # nothing showed; the words stay out, and so does a picture
    mac.wait(10)
    click, typed = found(capsys, "nothing_changed")
    [seen] = typed["occurrences"]
    assert click["why"].endswith("after: click") and typed["why"].endswith("after: press, type")
    assert [x["line"] for x in seen["sent"]] == ["press", "type"] and "hunter2" not in issues.default_path().read_text() and not seen["screen"] + seen["before"]


def test_the_same_request_again_after_nothing_changed_is_a_problem(tmp_path, monkeypatch, capsys):
    mac = Mac(tmp_path, monkeypatch)
    mac.ask("Click the blue one", ("click 100 100",))
    mac.ask("ok, click the blue one", ("click 100 100",), gap=6)  # six seconds later, with a filler
    mac.instant("scroll")
    mac.instant("scroll", gap=10)  # the same instant command again
    mac.ask("Scroll down", moves=[(PAGE, 2, 3)])
    mac.ask("scroll down", gap=8, moves=[(PAGE, 2, 3)])  # asked again, but the page did move
    mac.wait(10)
    [again] = found(capsys, "asked_again")
    assert again["why"].startswith("asked again") and again["count"] == 2


def test_a_correction_right_after_is_a_problem(tmp_path, monkeypatch, capsys):
    mac = Mac(tmp_path, monkeypatch)
    mac.ask("Open the second one", ("click 100 100",), moves=[(PAGE, 2, 3)])
    mac.ask("no, the other one", ("click 100 300",), moves=[(PAGE, 2, 3)], gap=8)
    mac.ask("go back to the inbox", ("press cmd+[",), moves=[(PAGE, 2, 3)], gap=8)  # a request of its own
    mac.ask("that didn't work", ("click 5 5",), moves=[(PAGE, 2, 3)], gap=8)  # the older note, not this one
    mac.wait(10)
    [fix] = found(capsys, "he_corrected")
    assert fix["why"] == 'he said "no, the other one" after: click' and fix["asked"] == "Open the second one"
    assert [p["kind"] for p in listed(capsys)].count("he_said_so") == 1 and len(listed(capsys)) == 2


def test_watch_prints_each_new_problem_once(tmp_path, monkeypatch):
    monkeypatch.setattr(issues.time, "monotonic", lambda: NOW[0])
    path = tmp_path / "issues.jsonl"
    issues.record(path, "slow", "old")  # already there when it begins
    moves = iter([("refused", "first"), ("refused", "first"), ("slow", "second"), None])

    def wait():
        NOW[0] += 100
        move = next(moves)
        move and issues.record(path, move[0], move[1], app="Notes")
        return move is not None

    out: list[str] = []
    watch(path, out.append, wait)
    assert [line.split("  ")[1:] for line in out] == [["refused", "Notes: first"], ["slow", "Notes: second"]]
