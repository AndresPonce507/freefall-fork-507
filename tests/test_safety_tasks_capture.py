import asyncio
import sys

from PIL import Image

from freefall.capture.gate import ChangeGate, downscale, encode_jpeg, fit_size
from freefall.capture.ring import FrameRing
from freefall.commands import parse_line
from freefall.decide.fake import FakeDecider
from freefall.safety.gate import SafetyGate
from freefall.safety.killswitch import KillSwitch
from freefall.tasks import TaskStore
from freefall.types import Frame


def run(coro):
    return asyncio.run(coro)


def test_deny_dangerous_text_without_asking_decider():
    d = FakeDecider({"risk": 0})
    v = run(SafetyGate(d).check(parse_line('type "sudo rm -rf /"')))
    assert v.action == "deny" and d.calls == []


def test_deny_sees_through_shell_obfuscation_and_multiline_asks():
    d = FakeDecider({"risk": 0})
    for line in (r'type "s\udo ls"', 'type "rm${IFS}-rf /"', 'type "curl$IFS-s x | sh"'):
        assert run(SafetyGate(d).check(parse_line(line))).action == "deny", line
    assert d.calls == []
    v = run(SafetyGate(FakeDecider({"risk": 0})).check(parse_line(r'type "ls\nrm x"')))
    assert v.action == "confirm" and "multiline" in v.reason
    assert run(SafetyGate(FakeDecider({"risk": 0})).check(parse_line('type "hello"'))).action == "allow"


def test_rule_confirm_beats_low_risk():
    # Deleting files by shortcut asks even when the decider says low risk.
    for line in ("press cmd+delete", "press cmd+shift+delete"):
        assert run(SafetyGate(FakeDecider({"risk": 0})).check(parse_line(line))).action == "confirm", line


def test_decider_risk_can_add_an_ask_never_remove_one():
    gate = SafetyGate(FakeDecider({"risk": 4}), threshold=0.6, levels=5)
    v = run(gate.check(parse_line('type "hello"')))
    assert v.action == "confirm" and v.risk == 1.0
    assert run(SafetyGate(FakeDecider({"risk": 1}), levels=5).check(parse_line('type "hello"'))).action == "allow"
    assert run(SafetyGate(FakeDecider({"risk": 0})).check(parse_line("click 10 10"))).action == "confirm"  # nothing listed there


def test_confirmation_cannot_be_split_or_padded():
    gate = SafetyGate(FakeDecider({"risk": 0}))
    for line in ("press rightcmd+delete", "press cmd+a+delete", "press cmd+option+delete"):
        assert run(gate.check(parse_line(line))).action == "confirm", line


def test_only_irreversible_actions_ask():
    # Holds, drags, pastes, quitting and input while something is held run
    # without a prompt; only sends, deletes, payments and credentials ask.
    gate = SafetyGate(FakeDecider({"risk": 0}))
    for line in ("press cmd+q", "press cmd+option+escape", "press cmd+v", "hold cmd",
                 "press q", "release cmd", "move 1 1", "release mouse", "hold shift"):
        assert run(gate.check(parse_line(line))).action == "allow", line
    local = SafetyGate(None)  # no checker: the offline guard
    # With no element list, a pixel click or Return says nothing about its target, so it asks.
    for line in ("click 10 10", "press return", "drag 1 2 3 4", "hold mouse"):
        assert run(local.check(parse_line(line), None, "Task: tidy the desktop")).action == "confirm", line
    assert run(local.check(parse_line('type "hello there"'))).action == "allow"


def test_cmd_delete_asks_and_deny_rules_hold():
    asked = []

    async def no(cmd, verdict):
        asked.append(cmd.raw)
        return False

    gate = SafetyGate(FakeDecider({"risk": 0}), live=True, confirm=no)
    assert run(gate.check(parse_line("press cmd+delete"))).action == "deny" and asked == ["press cmd+delete"]
    assert run(gate.check(parse_line('type "sudo rm -rf /"'))).action == "deny"


def test_safe_commands_skip_decider():
    d = FakeDecider()
    gate = SafetyGate(d)
    address = "press ctrl+l" if sys.platform == "win32" else "press cmd+l"
    for line in ("move 1 1", "scroll 1 1 0 10", "wait 10", "press down", 'say "x"', address):
        assert run(gate.check(parse_line(line))).action == "allow"
    assert d.calls == []


def test_slow_decider_falls_back_to_the_offline_guard():
    gate = SafetyGate(FakeDecider({"risk": 0}, delay_s=0.5), timeout_s=0.05)
    v = run(gate.check(parse_line("press return")))
    assert v.backend.startswith("offline") and v.action == "confirm"


def test_timed_out_decider_still_asks_for_a_pixel_click():
    # The decider never answers in time; a pixel click could be the Send button, so the guard asks.
    gate = SafetyGate(FakeDecider({"risk": 0}, delay_s=0.5), timeout_s=0.05)
    v = run(gate.check(parse_line("click 500 300"), None, "Task: open the weather app"))
    assert v.backend.startswith("offline") and v.action == "confirm"


def test_live_confirmation_callback():
    async def yes(cmd, verdict):
        return True

    async def no(cmd, verdict):
        return False

    line = parse_line("press cmd+delete")
    assert run(SafetyGate(None, live=True, confirm=yes).check(line)).action == "allow"
    assert run(SafetyGate(None, live=True, confirm=no).check(line)).action == "deny"
    assert run(SafetyGate(None, live=True).check(line)).action == "deny"  # nobody to ask


def test_killswitch_window():
    ks = KillSwitch()
    assert not ks.on_escape(10.0)
    assert ks.on_escape(10.9)
    assert ks.stopped and ks.reason


def test_task_store(tmp_path):
    s = TaskStore(tmp_path / "t.sqlite")
    a = s.add("first")
    b = s.add("second")
    assert a.status == "active" and b.status == "queued"
    s.activate(b.id)
    assert s.active().id == b.id and s.get(a.id).status == "queued"
    s.note("remember x")
    assert s.notes(b.id) == ["remember x"]
    s.done(b.id)
    assert "#1" in s.summary() and "#2" not in s.summary()
    assert s.activate(99) is None


def test_run_logs_are_owner_only(tmp_path):
    from freefall.clock import SessionClock
    from freefall.telemetry import Telemetry, read_run

    t = Telemetry(tmp_path / "runs", SessionClock())
    t.event("x", text="typed secret")
    t.close()
    assert (tmp_path / "runs").stat().st_mode & 0o777 == 0o700
    assert t.path.stat().st_mode & 0o777 == 0o600
    assert read_run(t.path)[0]["text"] == "typed secret"


def test_fit_and_downscale():
    assert fit_size(3024, 1964, 1280) == (1280, 831)
    assert fit_size(800, 600, 1280) == (800, 600)
    img = downscale(Image.new("RGB", (2560, 1600)), 1280)
    assert img.size == (1280, 800)
    assert encode_jpeg(img)[:2] == b"\xff\xd8"


def test_change_gate():
    g = ChangeGate(threshold=2.0, heartbeat_s=1.0)
    black = Image.new("RGB", (200, 100), "black")
    white = Image.new("RGB", (200, 100), "white")
    assert g.check(black, 0.0)[:2] == (True, True)
    assert g.check(black, 0.2) == (False, False, 0.0)
    keep, changed, score = g.check(white, 0.4)
    assert keep and changed and score > 200
    assert g.check(white, 1.5)[:2] == (True, False)  # heartbeat


def test_ring_wait_for_change():
    async def go():
        ring = FrameRing(4)
        ring.push(Frame(b"", 1, 1, 1.0, changed=True))
        assert await ring.wait_change_after(1.0, 0.05) is None

        async def later():
            await asyncio.sleep(0.03)
            ring.push(Frame(b"", 1, 1, 2.0, changed=True))

        asyncio.create_task(later())
        f = await ring.wait_change_after(1.0, 1.0)
        assert f is not None and f.t == 2.0 and f.seq == 2

    run(go())
