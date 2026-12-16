import stat
from types import SimpleNamespace

import pytest
from test_issues import GONE, listed

from freefall import issues
from freefall.cli import main
from freefall.telemetry import Telemetry
from freefall.types import Frame

JPEG = b"\xff\xd8made-up frame\xff\xd9"


NOW = [100.0]  # one fake time for the session clock and the engine's own


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(issues, "_typed_at", -1e9)  # nobody has typed yet
    monkeypatch.setattr(issues, "_secret", False)  # nor given a secret
    monkeypatch.setattr(issues.time, "monotonic", lambda: NOW[0])


def watch(tmp_path, age=0.0):  # a session whose newest made-up frame is `age` seconds old
    return Telemetry(tmp_path / "runs", SimpleNamespace(now=lambda: NOW[0]), session_id="s_1", screen=lambda: Frame(JPEG, 1, 1, NOW[0] - age))


def pictures():
    issues._pool.submit(int).result()  # the one writer has finished what it was given
    folder = issues.default_path().with_suffix("")
    return sorted(folder.iterdir()) if folder.is_dir() else []


def test_a_problem_keeps_the_screen_it_happened_on(tmp_path, capsys):
    t = watch(tmp_path)
    t.event("interrupt", reason=GONE)
    t.event("interrupt", reason=GONE)  # the same problem again: no second line, no second picture
    [pic] = pictures()
    assert pic.read_bytes() == JPEG and stat.S_IMODE(pic.stat().st_mode) == 0o600 and stat.S_IMODE(pic.parent.stat().st_mode) == 0o700
    assert main(["issues", "show", listed(capsys)[0]["id"]]) == 0 and f"screen: {pic}" in capsys.readouterr().out
    watch(tmp_path, age=11).event("provider_error", error="ProviderError: overloaded")
    assert len(pictures()) == 1 and issues.load(issues.default_path())[-1]["screen"] == ""


def test_typing_or_a_secret_request_keeps_no_picture(tmp_path, monkeypatch):
    t = watch(tmp_path)

    def fail(after, n):  # a problem `after` seconds later, a fresh frame held
        NOW[0] += after
        t.event("provider_error", error=f"ProviderError: {n}")

    t.event("task_start", task_id="1", instant="type")
    fail(12, "a")  # an instant `type`, however late
    t.event("task_start", task_id="2")
    t.event("turn", turn=1, context="Task: Write it\nFront app: Notes", elements=3)
    fail(12, "b")  # asked to type; no typing seen yet
    t.event("turn_done", turn=1, text='type "hello"\n', ttft_ms=1)
    fail(12, "c")  # a step after the typing
    t.event("task_start", task_id="5")
    fail(30, "x")  # long after plain typing, a new request: a picture again
    t.event("task_start", task_id="6")
    t.event("turn_done", turn=1, text='type "sk-ant-api03-abcdefghijklmnopqrstuvwxyz"\n', ttft_ms=1)  # a key typed into an editor stays on the screen
    t.event("task_start", task_id="7")
    fail(600, "k")  # however late: no picture
    assert len(pictures()) == 1
    monkeypatch.setattr(issues, "_secret", False)  # as if the brain began again
    t.event("task_start", task_id="3")
    t.event("turn", turn=1, context="Task: my password is hunter2\nFront app: Safari", elements=3)
    fail(12, "d")  # he gave a secret
    t.event("turn_done", turn=2, text='type "x"\n', ttft_ms=1)
    t.event("task_start", task_id="4")
    fail(5, "e")  # the next request fails while what he typed is on screen...
    watch(tmp_path).event("provider_error", error="ProviderError: g")  # ...or another session does
    assert len(pictures()) == 1
    fail(600, "f")  # a secret can still be on the screen long after: never a picture again
    assert len(pictures()) == 1


def test_a_password_manager_in_front_is_never_pictured(tmp_path, monkeypatch):
    monkeypatch.setattr(issues, "REPEAT_S", 0)  # each app's problem is written, not folded into the first
    t = watch(tmp_path)
    for n, app in enumerate(("1Password", "Passwords", "Keychain Access", "Bitwarden", "Authy Desktop", "KeePassXC", "Proton Pass", "Contraseñas")):
        t.front(app)  # the client says what is in front
        t.event("provider_error", error=f"ProviderError: {n}")
    t.front("Safari")
    t.event("task_start", task_id="1")
    t.event("turn", turn=1, context="Task: Open it\nFront app: LastPass", elements=3)  # or the request's own screen says so
    t.event("provider_error", error="ProviderError: last")
    assert pictures() == []
    t.event("turn", turn=1, context="Task: Open it\nFront app: Safari", elements=3)
    t.event("provider_error", error="ProviderError: ok")
    assert len(pictures()) == 1


def test_only_the_newest_pictures_stay_and_fixed_ones_go(tmp_path, monkeypatch):
    monkeypatch.setattr(issues, "REPEAT_S", 0)
    t = watch(tmp_path)
    old = issues.default_path().with_suffix("") / "5.jpg"  # a week old, whatever its place in the order
    old.parent.mkdir(mode=0o700, parents=True)
    old.write_bytes(b"old")
    for _ in range(44):
        t.event("provider_error", error="ProviderError: busy")
    t.event("interrupt", reason=GONE)
    assert len(pictures()) == 40 and not old.exists()  # the writer is done: only the newest are left
    victim = tmp_path / "victim.jpg"
    victim.write_bytes(b"not his")
    issues.write(issues.default_path(), {"at": "2026-12-15T00:00:00Z", "kind": "refused", "why": "planted", "screen": str(victim)})
    for pid in (issues.fingerprint("step_failed", "", "off_target_window: blocked by another app's window"), issues.fingerprint("refused", "", "planted")):
        main(["issues", "fixed", pid, "ok"])
    assert len(pictures()) == 39 and victim.exists()  # his problem's picture went; a planted path went nowhere


def test_a_folder_that_cannot_be_written_still_gets_its_line(tmp_path):
    t = watch(tmp_path)
    folder = issues.default_path().with_suffix("")
    folder.parent.mkdir(parents=True)
    (tmp_path / "elsewhere").mkdir()
    folder.symlink_to(tmp_path / "elsewhere")  # a planted link at the folder
    t.event("interrupt", reason=GONE)
    folder.unlink()
    folder.mkdir(mode=0o500)  # nobody can write to it
    t.event("provider_error", error="ProviderError: x")
    assert pictures() == [] and not list((tmp_path / "elsewhere").iterdir())
    assert [r["screen"] for r in issues.load(issues.default_path())] == ["", ""]
