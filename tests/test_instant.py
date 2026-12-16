"""Instant commands: matched before any model call, run through the safety
gate and the session's mode. No TCP, no model, no key, no real input."""

import asyncio
import json
import socket
import statistics
import time
from contextlib import asynccontextmanager
from io import BytesIO
from tempfile import TemporaryDirectory

import pytest
from PIL import Image
from websockets.asyncio.client import unix_connect
from websockets.asyncio.server import unix_serve

from freefall import instant
from freefall.commands import Command, Rejected, parse_line
from freefall.config import Config
from freefall.safety.gate import SafetyGate
from freefall.server import Hub
from freefall.server.session import HEADER


# ------------------------------------------------------------------ grammar
@pytest.mark.parametrize(
    "text, kind, extra",
    [
        ("scroll down", "scroll", dict(dy=960)),
        ("Scroll up 5", "scroll", dict(dy=-1200)),
        ("scroll down by 2 notches", "scroll", dict(dy=480)),
        ("scroll down a bit", "scroll", dict(dy=240)),
        ("scroll up a lot", "scroll", dict(dy=-1920)),
        ("please scroll down.", "scroll", dict(dy=960)),
        ("next tab", "press", dict(keys=("control", "tab"))),
        ("go to the previous tab", "press", dict(keys=("control", "shift", "tab"))),
        ("zoom in", "press", dict(keys=("cmd", "="))),
        ("zoom out", "press", dict(keys=("cmd", "-"))),
        ("press cmd+t", "press", dict(keys=("cmd", "t"))),
        ("press command shift t", "press", dict(keys=("cmd", "shift", "t"))),
        ("press return", "press", dict(keys=("return",))),
        ("click", "click", dict(count=1, button="left")),
        ("double click", "click", dict(count=2)),
        ("right-click here", "click", dict(button="right")),
        ("type hello world", "type", dict(text="hello world")),
        ("type este mensaje", "type", dict(text="este mensaje")),
        ('type "see you at 5, ok"', "type", dict(text="see you at 5, ok")),
        ("open Safari", "open", dict(text="Safari")),
        ("open the Downloads folder", "open", dict(text="Downloads")),
        ("open System Settings", "open", dict(text="System Settings")),
        ("open ~/Projects", "open", dict(text="~/Projects")),
        ("open Gmail", "open", dict(text="https://mail.google.com")),
        ("go to whatsapp web", "open", dict(text="https://web.whatsapp.com")),
    ],
)
def test_grammar_matches(text, kind, extra):
    m = instant.match(text)
    assert m is not None and m.kind == kind
    for k, v in extra.items():
        assert getattr(m, k) == v


def lines_for(text):
    from freefall.server.listen import Screen, step
    st = step(text, Screen(128, 96))
    return st and list(st.lines)


def test_spoken_punctuation_is_typed_as_the_mark():
    said = {"type thanks comma see you tomorrow": "thanks, see you tomorrow", "type is it ready question mark": "is it ready?",
            "type great exclamation mark": "great!", "type all done period": "all done.", "type Commander": "Commander"}
    for text, typed in said.items():
        assert instant.match(text).text == typed, text
    assert instant.match('type "thanks comma"').text == "thanks comma"  # quoted: his exact words
    assert instant.match("type the word comma") is None  # a task for the model, which types the word
    assert instant.match("type hello new line bye") is None  # a typed line break would send; the model presses Return


def test_dictated_text_is_typed_on_the_mac_and_his_self_corrections_are_applied():
    assert instant.match("type thanks for the update on friday").kind == "type"  # a preposition is ordinary text
    assert instant.match("type book a flight to Panama then open Safari") is None  # "then" is a task for the model
    assert instant.match("type see you Friday no wait Saturday").text == "see you Saturday"  # his last word wins
    for said in ("see you Friday at noon no wait Saturday", "buy 2 apples no wait 3", "send John the report no I meant Mary"):
        assert instant.match("type " + said) is None, said  # a one-word fix of another kind of word is Claude's to place
    assert instant.match("running late sorry Ana") is None  # "sorry" is ordinary; never rewritten here
    for said in ("write hello to Ana", "escribe hola a Ana", "write to Ana that I am late", "write Ana a message", "write good luck to my boss"):
        assert instant.match(said) is None, said  # for a person: Claude opens the chat first
    assert instant.plan(instant.match("type hello scratch that"), 100, 100) == []  # cancelled: nothing typed


def test_a_web_address_is_opened_by_the_mac_alone_in_the_browser_he_names():
    site = ['open "https://bloomberg.com"']
    for text in ("go to bloomberg.com", "open bloomberg.com", "OK go to bloomberg dot com", "bloomberg.com", "visit bloomberg.com please"):
        assert lines_for(text) == site, text
    assert lines_for("take me to bloomberg dot co dot uk") == ['open "https://bloomberg.co.uk"']
    assert lines_for("open bloomberg.com/markets") == ['open "https://bloomberg.com/markets"']
    assert lines_for("open notes.com") == ['open "https://notes.com"']  # an ending makes it an address, whatever apps exist
    assert lines_for("go to bloomberg.com on chrome") == ['open "Google Chrome"', *site]
    assert lines_for("open bloomberg dot com in safari") == ['open "Safari"', *site]
    for text in ("email bloomberg.com about the deal", "open example dot com and search for shoes", "go to chapter 3"):
        assert lines_for(text) is None, text  # a bigger task, or no address: Claude's
    for said, line in (("Open Chrome, please.", 'open "Chrome"'), ("Go to gmail.com.", 'open "https://gmail.com"'),
                       ("Open google.com.", 'open "https://google.com"'), ("Open settings.", 'open "settings"')):
        assert lines_for(said) == [line], said  # dictation adds a capital, a comma before please and a full stop
    assert lines_for("go to the next tab") == ["press control+tab"]
    assert lines_for("open gmail") == ['open "https://mail.google.com"']


@pytest.mark.parametrize(
    "text",
    [
        "find the cheapest flight to Lisbon",
        "open settings and turn on dark mode",
        "open a new tab",
        "open the file in Preview",
        "type a reply to Anna",
        "type thanks, see you then",
        "press the blue button",
        "scroll down and click buy",
        "scroll down 500",
        "click the Send button",
        "again",  # no scroll yet
        "a little more",
        "",
        "   ",
        "type",
        "open",
        "go to Zillow",
        "type hello um world",  # a filler inside his text is not stripped: Claude gets it
        "type type hello",
        "type este",  # "este" alone is a filler; words after it make it text
        "type hello press enter",
    ],
)
def test_everything_else_goes_to_the_model(text):
    assert instant.match(text) is None


def test_site_names_open_their_web_address_as_a_gated_line():
    assert instant.plan(instant.match("open Gmail"), 640, 400) == ['open "https://mail.google.com"']
    cmd = parse_line('open "https://mail.google.com"')
    assert isinstance(cmd, Command) and cmd.verb == "open"
    assert SafetyGate().needs_risk_check(cmd)


def test_again_and_a_little_more_only_within_15_s_of_a_scroll():
    last = (100.0, 0, 360)
    again = instant.match("again", last_scroll=last, now=114.9)
    assert again.kind == "repeat" and again.scale == 1.0
    less = instant.match("a little less", last_scroll=last, now=101)
    assert less.kind == "repeat" and less.scale == 0.5
    assert instant.plan(less, 200, 100) == ["scroll 100 50 0 180"]
    assert instant.plan(again, 200, 100) == ["scroll 100 50 0 360"]
    assert instant.match("again", last_scroll=last, now=115.1) is None
    assert instant.match("keep going", last_scroll=(0, 0, -120), now=3).dy == -120
    # Half of a one-line scroll is still one line, same direction.
    assert instant.plan(instant.match("a bit less", last_scroll=(0, 0, -40), now=1), 10, 10) == ["scroll 5 5 0 -40"]


def test_a_little_is_a_small_scroll():
    def lines(text, last=None):
        return instant.plan(instant.match(text, last_scroll=last, now=101), 640, 400)

    assert [lines(said, (100.0, 0, 240)) for said in ("a little more", "a bit more", "un poco más", "scroll down a little more")] == [["scroll 320 200 0 240"]] * 4
    assert [lines("scroll down a little"), lines("scroll down a little more")] == [["scroll 320 200 0 240"]] * 2  # with nothing before it to go on from
    assert lines("scroll down a little bit scroll down a little more") == ["scroll 320 200 0 240", "scroll 320 200 0 240"]  # twice in one breath


def test_a_little_more_is_the_same_small_step_every_time():
    """Real use 2: 240, 400, 200, 100 px; each "a little more" took half of the one before."""
    def next_step(said, last):
        (line,) = instant.plan(instant.match(said, last_scroll=last, now=101), 640, 400)
        return int(line.split()[-1])

    for last, step in (((100.0, 0, 240), 240), ((100.0, 0, 400), 240), ((100.0, 0, -960), -240)):
        steps = [next_step("Scroll down a little more" if step > 0 else "a little more", last)]
        steps += [next_step("a little more", (100.0, 0, steps[-1])) for _ in range(3)]
        assert steps == [step] * 4, steps


def test_plan_lines_parse_and_pass_through_the_gate():
    lines = []
    for text in ["scroll down", "next tab", "zoom in", "press cmd+t", "type hi", "open Safari"]:
        lines += instant.plan(instant.match(text), 640, 400)
    assert lines == [
        "scroll 320 200 0 960", "press control+tab", "press cmd+=", "press cmd+t", 'type "hi"', 'open "Safari"',
    ]
    for line in lines:
        assert isinstance(parse_line(line, width=640, height=400), Command)
    # The click needs the pointer; outside the frame it is refused.
    click = instant.match("click")
    assert instant.plan(click, 640, 400, (10, 20)) == ["click 10 20"]
    assert instant.plan(instant.match("right click"), 640, 400, (10, 20)) == ["click 10 20 right"]
    assert instant.plan(instant.match("double click"), 640, 400, (10, 20)) == ["double 10 20"]
    with pytest.raises(instant.InstantError):
        instant.plan(click, 640, 400, None)
    with pytest.raises(instant.InstantError):
        instant.plan(click, 640, 400, (700, 20))
    # Scrolls land at the pointer when it is over the frame.
    assert instant.plan(instant.match("scroll up"), 640, 400, (5, 6)) == ["scroll 5 6 0 -960"]


def test_open_is_a_gated_command():
    cmd = parse_line('open "Safari"')
    assert isinstance(cmd, Command) and cmd.verb == "open" and cmd.args["text"] == "Safari"
    assert isinstance(parse_line('open ""'), Rejected)
    assert SafetyGate().needs_risk_check(cmd)
    # Scrolls and the tab and zoom combos are navigation: no risk call.
    for text in ["scroll down", "next tab", "previous tab", "zoom in", "zoom out"]:
        line = instant.plan(instant.match(text), 640, 400)[0]
        assert not SafetyGate().needs_risk_check(parse_line(line, width=640, height=400)), line
    # Dangerous text typed instantly is still denied by the gate's rules.
    deny = asyncio.run(SafetyGate().check(parse_line(instant.plan(instant.match('type "sudo rm -rf /"'), 10, 10)[0])))
    assert deny.action == "deny"


def test_pointer_maps_through_region_or_display():
    class F:
        width, height = 128, 96
        meta = {"display": 7}

    displays = {7: {"id": 7, "width_pt": 64, "height_pt": 48, "scale": 2, "origin": [100, 50]}}
    assert instant.pointer_in_frame(110, 60, F, displays) == (20, 20)
    assert instant.pointer_in_frame(99, 60, F, displays) is None
    assert instant.pointer_in_frame(110, 60, F, {}) is None
    F.meta = {"display": 7, "region": [0, 0, 256, 192]}
    assert instant.pointer_in_frame(128, 96, F, displays) == (64, 48)
    assert instant.pointer_in_frame(float("nan"), 1, F, displays) is None


# ------------------------------------------------------------- session wire
def frame(seq=17):
    buf = BytesIO()
    Image.new("RGB", (128, 96), "white").save(buf, "JPEG")
    return HEADER.pack(1, 0.5, seq) + buf.getvalue()


async def send(ws, kind, **data):
    await ws.send(json.dumps(dict(type=kind, data=data)))


async def until(ws, kind, **fields):
    async with asyncio.timeout(3):
        while True:
            event = json.loads(await ws.recv())
            data = event["data"]
            if event["type"] == kind and fields.items() <= data.items():
                return data


class NoNetwork:
    """Fails and counts any attempt to reach the network (unix sockets pass)."""

    def __init__(self, monkeypatch):
        self.calls = []
        real_connect = socket.socket.connect
        real_connect_ex = socket.socket.connect_ex
        me = self

        def connect(sock, address):
            if sock.family in (socket.AF_INET, socket.AF_INET6):
                me.calls.append(("connect", address))
                raise AssertionError(f"network call to {address}")
            return real_connect(sock, address)

        def connect_ex(sock, address):
            if sock.family in (socket.AF_INET, socket.AF_INET6):
                me.calls.append(("connect_ex", address))
                raise AssertionError(f"network call to {address}")
            return real_connect_ex(sock, address)

        def getaddrinfo(*args, **kwargs):
            me.calls.append(("getaddrinfo", args[:2]))
            raise AssertionError("DNS lookup")

        def no_model(*args, **kwargs):
            me.calls.append(("model", args[:1]))
            raise AssertionError("a model was built")

        monkeypatch.setattr(socket.socket, "connect", connect)
        monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
        monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
        monkeypatch.setattr("freefall.server.session.get_provider", no_model)


@asynccontextmanager
async def client(mode="dry-run", **cfg):
    # A real provider spec that cannot run here: instant commands must not need it.
    config = Config(**{"provider": "claude-plan", "decider": "local", "stt": "fake:search", **cfg})
    hub = Hub(config)
    with TemporaryDirectory(dir="/tmp") as tmp:
        path = tmp + "/ws"
        async with unix_serve(hub.websocket, path), unix_connect(path, uri="ws://localhost/v1/session") as ws:
            await send(
                ws, "session.create", mode=mode, modes=["dry-run", "background", "drive"], drive_consent=True,
                displays=[dict(id=7, width_pt=64, height_pt=48, scale=2, origin=[100, 50])],
            )
            await until(ws, "computer.label.updated", label="Listening")
            await ws.send(frame())
            await send(ws, "media.frame.meta", seq=17, display=7)
            s = next(iter(hub.sessions))
            await s.ring.wait_first()
            yield ws, s


async def ack(ws, c, ok=True, error=None):
    r = dict(cmd_id=c["cmd_id"], at=1, ok=ok)
    if error:
        r["error"] = error
    await send(ws, "computer.command.results", results=[r])


def test_done_check_scroll_down_text_to_posted_event_under_50_ms_no_network(monkeypatch):
    """Done check: typed "scroll down" -> `computer.commands` posted to the
    client and acknowledged, under 50 ms, with zero network calls."""
    for name in ("OPENAI_API_KEY", "OPENROUTER_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    net = NoNetwork(monkeypatch)
    to_command, to_ack = [], []

    async def run():
        async with client("dry-run") as (ws, s):
            for i in range(7):
                t0 = time.perf_counter()
                await send(ws, "input.text.append", text="scroll down")
                c = (await until(ws, "computer.commands"))["cmds"][0]
                to_command.append((time.perf_counter() - t0) * 1000)
                assert c["line"] == "scroll 64 48 0 960" and c["mode"] == "dry-run"
                await ack(ws, c)
                report = await until(ws, "clock.report", cmd_id=c["cmd_id"])
                to_ack.append((time.perf_counter() - t0) * 1000)
                assert report["inf"] is not None
                await until(ws, "computer.label.updated", label="Listening")
                await asyncio.wait_for(s.job, 1)

    asyncio.run(run())
    print(f"\ninstant scroll: text->posted median {statistics.median(to_command):.1f} ms "
          f"(max {max(to_command):.1f}), text->acknowledged median {statistics.median(to_ack):.1f} ms "
          f"(max {max(to_ack):.1f}), network calls {len(net.calls)}")
    assert net.calls == []
    assert statistics.median(to_command) < 50
    assert statistics.median(to_ack) < 50


def test_instant_runs_through_gate_and_mode(monkeypatch):
    NoNetwork(monkeypatch)

    async def run():
        async with client("background") as (ws, s):
            await send(ws, "input.text.append", text="next tab")
            safety = await until(ws, "computer.safety.finished")
            assert safety["outcome"] == "allow"  # control+tab is a safe navigation combo
            c = (await until(ws, "computer.commands"))["cmds"][0]
            assert c["line"] == "press control+tab" and c["mode"] == "background"
            await ack(ws, c)
            done = await until(ws, "task.updated", state="done")
            assert done["title"] == "next tab"
            await asyncio.wait_for(s.job, 1)

            # The gate's rules apply: dangerous text is denied, nothing is sent.
            await send(ws, "input.text.append", text='type "sudo rm -rf ~"')
            assert (await until(ws, "computer.safety.finished"))["outcome"] == "block"
            err = await until(ws, "error", code="instant")
            assert "did not run" in err["message"]
            await asyncio.wait_for(s.job, 1)
            assert not any(v == "type" for _, v, _ in s.acted)

    asyncio.run(run())


def test_again_repeats_the_last_scroll_and_click_uses_the_pointer(monkeypatch):
    NoNetwork(monkeypatch)
    told = []

    async def run():
        async with client("drive") as (ws, s):
            await send(ws, "input.text.append", text="scroll down 2", pointer=dict(x=110, y=60))
            c = (await until(ws, "computer.commands"))["cmds"][0]
            assert c["line"] == "scroll 20 20 0 480" and c["mode"] == "drive"
            await ack(ws, c)
            await asyncio.wait_for(s.job, 1)
            # No pointer with this request (typed): the frame centre.
            await send(ws, "input.text.append", text="a little more")
            c = (await until(ws, "computer.commands"))["cmds"][0]
            assert c["line"] == "scroll 64 48 0 240"
            await ack(ws, c)
            await asyncio.wait_for(s.job, 1)
            # A typed "click" has no pointer: nothing is clicked.
            await send(ws, "input.text.append", text="click")
            assert "pointer" in (await until(ws, "error", code="instant"))["message"]
            await asyncio.wait_for(s.job, 1)
            await send(ws, "input.text.append", text="click", pointer=dict(x=110, y=60))
            q = await until(ws, "confirm.request")  # no element list: the offline guard asks first
            await send(ws, "confirm.reply", confirm_id=q["confirm_id"], approved=True)
            c = (await until(ws, "computer.commands"))["cmds"][0]
            assert c["line"] == "click 20 20" and c["target"] == dict(x=20, y=20, display=7)
            await ack(ws, c)
            await asyncio.wait_for(s.job, 1)
            # Outside the frame: no click, a plain-words error.
            await send(ws, "input.text.append", text="click", pointer=dict(x=10, y=10))
            assert "pointer" in (await until(ws, "error", code="instant"))["message"]
            await asyncio.wait_for(s.job, 1)
            # An app that is gone since the list was read goes to Claude.
            class Planner:
                name, timing = "fake:test", None

                async def stream(self, messages, **kw):
                    told.extend(m.content for m in messages)
                    yield 'done "ok"\n'

            monkeypatch.setattr("freefall.server.session.get_provider", lambda *a, **k: Planner())
            await send(ws, "input.text.append", text="open Notes app")
            c = (await until(ws, "computer.commands"))["cmds"][0]
            assert c["line"] == 'open "Notes"'
            await ack(ws, c, ok=False, error="open_not_found")
            await until(ws, "computer.label.updated", label="Thinking")  # Claude takes it, told so; he hears no error
            assert any("no app or folder has that name" in m for m in told)

    asyncio.run(run())


def test_unmatched_text_still_goes_to_the_model(monkeypatch):
    built = []

    class Planner:
        name = "fake:test"
        timing = None

        async def stream(self, *a, **kw):
            yield 'done "ok"\n'

    def provider(*args, **kwargs):
        built.append(args[0])
        return Planner()

    monkeypatch.setattr("freefall.server.session.get_provider", provider)

    async def run():
        async with client("dry-run", decider="fake") as (ws, s):
            await send(ws, "input.text.append", text="find the cheapest flight")
            await until(ws, "computer.label.updated", label="Thinking")
            await ack(ws, (await until(ws, "computer.commands"))["cmds"][0])  # the model's done line
            await asyncio.wait_for(s.job, 3)
            # "again" with no scroll in the last 15 s is not instant either.
            await send(ws, "input.text.append", text="again")
            await until(ws, "computer.label.updated", label="Thinking")
            await ack(ws, (await until(ws, "computer.commands"))["cmds"][0])
            await asyncio.wait_for(s.job, 3)

    asyncio.run(run())
    assert built == ["claude-plan", "claude-plan"]


# ------------------------------------------------------------- round 10: quick rows
def said(text, app=None, menu=()):
    found = instant.match(text, app=app, menu=menu)
    return found and instant.plan(found, 640, 400)


def test_everyday_commands_run_on_the_mac_at_once(monkeypatch):
    monkeypatch.setattr("freefall.apps.installed", lambda: ["Safari", "Google Chrome", "Finder", "Claude", "Notes", "Mail"])
    web, new_tab, close_tab = "Google Chrome", ["press cmd+t"], ["press cmd+w"]
    table = [  # said, front app, lines
        ("new tab", "Finder", new_tab), ("open a new tab", web, new_tab), ("nueva pestaña", "Terminal", new_tab),
        ("close this tab", web, close_tab), ("cierra la pestaña", "Safari", close_tab),
        ("reopen the last closed tab", web, ["press cmd+shift+t"]), ("reabre la pestaña cerrada", "Safari", ["press cmd+shift+t"]),
        ("go back", "Safari", ["press cmd+["]), ("regresa", "Finder", ["press cmd+["]), ("go forward", web, ["press cmd+]"]),
        ("reload", web, ["press cmd+r"]), ("refresca la página", "Safari", ["press cmd+r"]), ("find on this page", web, ["press cmd+f"]),
        ("go to the top of the page", web, ["press cmd+up"]), ("baja hasta el final", web, ["press cmd+down"]),
        ("full screen", "Notes", ["press control+cmd+f"]), ("hit enter", "Notes", ["press return"]), ("presiona escape", "Notes", ["press escape"]),
        ("take a screenshot", "Notes", ["press cmd+shift+3"]), ("muestra el escritorio", "Notes", ["press f11"]),
        ("abre Safari", None, ['open "Safari"']), ("abre la aplicación Claude", None, ['open "Claude"']), ("abre el Finder", None, ['open "Finder"']),
        ("open the Claude desktop app", None, ['open "Claude"']), ("open the Claude app", None, ['open "Claude"']), ("Open Safari?", None, ['open "Safari"']),
        ("open Finder,", None, ['open "Finder"']), ("abre el correo", None, ['open "correo"']), ("oye Freefall abre Chrome por favor", None, ['open "Chrome"']), ("ve a bbc.com", None, ['open "https://bbc.com"']), ("abre las descargas", None, ['open "Downloads"']),
        ("baja", None, ["scroll 320 200 0 960"]), ("sube un poco", None, ["scroll 320 200 0 -240"]), ("baja un poquito", None, ["scroll 320 200 0 240"]),
        ("siguiente pestaña", None, ["press control+tab"]), ("ve a la pestaña anterior", None, ["press control+shift+tab"]),
        ("escribe hola", None, ['type "hola"']), ("presiona comando t", None, new_tab),
        ("acércate", None, ["press cmd+="]), ("aléjate", None, ["press cmd+-"]),
    ]
    for text, app, lines in table:
        assert said(text, app) == lines, text
    for text, app in (("close tab", "Notes"), ("close tab", "Finder"), ("reload", "Mail"), ("go back", "TextEdit"), ("new tab", None)):
        assert said(text, app) is None, (text, app)  # the keys mean something else there: Claude's
    item = {"path": ["Shell", "Close Tab"], "keys": "cmd+shift+w", "enabled": True}
    assert said("close tab", "Safari", [item]) == ["press cmd+shift+w"]  # the app's own menu item gives the keys
    assert said("close tab", "Safari", [{**item, "enabled": False}]) is None
    assert said("forward", "Mail", [{"path": ["Message", "Forward"], "keys": "cmd+shift+f", "enabled": True}]) is None  # that Forward is the email's
    NoNetwork(monkeypatch)

    async def typed():  # the session hands the front app over, so "reload" runs where it means that
        async with client("dry-run") as (ws, s):
            s.front = "Safari"
            await send(ws, "input.text.append", text="reload")
            c = (await until(ws, "computer.commands"))["cmds"][0]
            assert c["line"] == "press cmd+r"
            await ack(ws, c)
            await asyncio.wait_for(s.job, 1)

    asyncio.run(typed())


def test_two_quick_commands_joined_by_and_run_in_order(monkeypatch):
    monkeypatch.setattr("freefall.apps.installed", lambda: ["Safari", "Google Chrome", "Notes"])
    for text, lines in (
        ("open Chrome and go to youtube", ['open "Chrome"', 'open "https://www.youtube.com"']),
        ("abre Safari y ve a bbc.com", ['open "Safari"', 'open "https://bbc.com"']),
        ("open Safari and new tab", ['open "Safari"', "press cmd+t"]),  # the second half is judged in the app the first one opens
        ("scroll down and zoom in", ["scroll 320 200 0 960", "press cmd+="]),
    ):
        assert said(text) == lines, text
    assert said("go back and reload", "Safari") == ["press cmd+[", "press cmd+r"]
    for text in ("open settings and log out", "open Safari and book a flight", "scroll down and click buy", "open Notes and type hello"):
        assert said(text) is None, text  # one half is not quick: the whole goes to Claude
    for text, typed in (('type "salt and pepper"', "salt and pepper"), ('escribe "sal y pimienta"', "sal y pimienta")):
        assert instant.match(text).text == typed  # a typed text keeps its "and"


def test_a_search_said_out_loud_opens_its_results():
    from freefall.safety.addresses import plain_address
    web = "Google Chrome"
    for text, app, url in (
        ("google cats", None, "https://www.google.com/search?q=cats"),
        ("search youtube for lo fi beats", None, "https://www.youtube.com/results?search_query=lo+fi+beats"),
        ("search on amazon for usb c cable", None, "https://www.amazon.com/s?k=usb+c+cable"),
        ("busca café en google", None, "https://www.google.com/search?q=caf%C3%A9"),
        ("busca gatos en youtube", None, "https://www.youtube.com/results?search_query=gatos"),
        ("search for the weather in Panama", web, "https://www.google.com/search?q=the+weather+in+Panama"),
        ("google maps", None, "https://maps.google.com"),
    ):
        assert said(text, app) == [f'open "{url}"'], text
        assert plain_address(url), url  # the address guard lets his own words through on an everyday site
    assert said("search for shoes", "Notes") is None  # another app has its own search: as today
    assert said("search for flights to Panama and book one", web) is None  # more than a search: all Claude's


def test_words_that_only_mention_a_command_do_not_run_it():
    for text in ("how do I open a new tab", "don't go back", "I need to reload the printer", "close tab is greyed out",
                 "no hit enter", "the back door", "baja la voz", "para ir a la tienda"):
        assert said(text, "Google Chrome") is None, text
    assert instant.match("type new tab", app="Safari") is None  # typed by Claude, never pressed
    assert instant.match("type hello and goodbye") is None  # as before: a typed sentence with "and" is Claude's


def test_volume_mute_and_play_words_run_on_the_mac_at_once():
    for lines, words in (
        (["press volumeup"], ("volume up", "louder", "turn it up", "sube el volumen", "más alto")),
        (["press volumedown"], ("volume down", "quieter", "baja el volumen", "más bajo")),
        (["press muteon"], ("mute", "silencia")),
        (["press muteoff"], ("unmute", "quita el silencio")),
        (["press playpause"], ("play", "pause", "resume", "pausa", "reproduce", "dale play", "stop the music", "para la música")),
        (["press nexttrack"], ("next song", "skip", "siguiente canción")),
        (["press previoustrack"], ("previous song",)),
        (["press cmd+shift+3"], ("take a screenshot", "toma una captura")),
        (["press f11"], ("show desktop", "muestra el escritorio")),
    ):
        for text in words:
            assert said(text, "Notes") == lines, text
        cmd = parse_line(lines[0], width=640, height=400)  # a real line, and one the gate does not stop to ask a model about
        assert isinstance(cmd, Command) and not SafetyGate().needs_risk_check(cmd), lines
    for text in ("play Despacito", "stop", "volume up 3 times", "set the volume to 30", "turn it up to eleven", "how do I mute this",
                 "pause the printer", "skip it", "next one", "skip ahead"):
        assert said(text, "Notes") is None, text  # a name, a number or a mention: Claude's
    from freefall import quick
    from freefall.elements import ElementTable
    page = ElementTable("t", 1, 640, 400, {1: {"role": "AXButton", "title": "Play (k)"}, 2: {"role": "AXStaticText", "title": "Pause"}})
    assert quick.names(page) == {"play", "k"} and not quick.names(None)
    assert instant.match("play", listed=quick.names(page)) is None  # the page's own Play button is listed: it wins
    assert said("pause", "Safari") == ["press playpause"] and instant.match("next song", listed=frozenset({"play"})) is not None


# ------------------------------------------------------------------ round 10: words slightly off
def test_apps_open_however_he_says_it(monkeypatch):
    monkeypatch.setattr("freefall.apps.installed", lambda: ["Messages", "Mail", "Notes", "Calendar", "Safari", "Google Chrome", "WhatsApp", "ChatGPT", "1Password", "Claude"])
    for text, lines in (
        ("open message", ['open "Messages"']), ("opens messages", ['open "messages"']), ("open, messages", ['open "messages"']),
        ("I need you to open Messages", ['open "Messages"']), ("um open uh Chrome", ['open "Chrome"']), ("puedes abrir mensajes", ['open "mensajes"']),
        ("ábreme Safari", ['open "Safari"']), ("open chat GPT", ['open "ChatGPT"']), ("open whats app", ['open "WhatsApp"']),
        ("open the one password", ['open "1Password"']), ("open cloud desktop", ['open "Claude"']), ("open chat gpt dot com", ['open "https://chatgpt.com"']),
        ("go to my calendar", ['open "Calendar"']), ("open Safari and Notes", ['open "Safari"', 'open "Notes"']),
    ):
        assert said(text) == lines, text
    for text in ("open the door, please", "I need you to open Messages and text Ana", "open notes about the meeting", "open Safari and check for new mail"):
        assert said(text) is None, text  # room talk, or more than an app: Claude's
    assert instant.match("go to settings", listed=frozenset({"settings"})) is None  # the page's own Settings button wins
    monkeypatch.setattr("freefall.apps.installed", lambda: ["Chat GPT", "Chat-GPT"])
    assert said("open chatgpt") is None  # two that fit: Claude's


def test_small_everyday_phrases_run_at_once():
    web = "Google Chrome"
    for text, app, lines in (
        ("scrolldown", None, ["scroll 320 200 0 960"]), ("zoom in a bit", web, ["press cmd+="]), ("acércalo", web, ["press cmd+="]),
        ("page down", None, ["press pagedown"]), ("bookmark this page", web, ["press cmd+d"]), ("press the down arrow", None, ["press down"]),
        ("Scroll up a little bit higher", None, ["scroll 320 200 0 -240"]), ("Scroll down a tiny bit higher", None, ["scroll 320 200 0 240"]),
        ("scroll up higher", None, ["scroll 320 200 0 -960"]), ("scroll down lower", None, ["scroll 320 200 0 960"]), ("scroll a little", None, ["scroll 320 200 0 240"]),
        ("scroll down to the bottom of the page", web, ["press cmd+down"]), ("scroll up to the top", web, ["press cmd+up"]),
        ("baja hasta abajo del todo", web, ["press cmd+down"]), ("sube un poquito más", None, ["scroll 320 200 0 -240"]),
        ("keep scrolling down slowly", None, ["scroll 320 200 0 120"]), ("open the second tab", web, ["press cmd+2"]), ("type um hello", None, ['type "hello"']), ("write hello how are you", None, ['type "hello how are you"']),
    ):
        assert said(text, app) == lines, text
    for text, app in (("open the second tab", "Finder"), ("bookmark this page", "Notes"), ("write an email to Ana", None), ("write a poem", None),
                      ("write me a poem", None), ("type hello um world", None), ("scroll down to the middle of the page", None), ("scroll", None), ("write your name here", None)):
        assert said(text, app) is None, text  # the keys mean something else there, or a task: Claude's
    from freefall.server import listen

    assert listen.noise("testing one two three") and not listen.noise("two") and not listen.noise("test two of the file")
    assert listen._SHOW_AT.match("show me where the settings are")[1] == "the settings"


def test_no_return_right_after_opening_an_app():
    for text in ("open Messages and press return", "abre Mensajes y presiona enter", "open Mail and press space", "open Mail and press command shift d",
                 "open Mail and press command return", "open Mail and press control m"):
        assert instant.match(text, app="Finder") is None, text  # Return would land on the old app's list
    assert instant.match("open Safari and press command t", app="Finder").kind == "seq"
