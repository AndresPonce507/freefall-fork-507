import json
import stat
from types import SimpleNamespace

import pytest
from test_issues import listed, tele

from freefall import issues
from freefall.cli import main
from freefall.telemetry import Telemetry
from freefall.types import Frame

SECRETS = [  # what is said or echoed, and the piece that must never be in the list
    ("used sk-ant-api03-abcdefghijklmnopqrstuvwxyz", "abcdefghijklm"),
    ("the password is correct horse battery", "horse"),  # a password of ordinary words
    ("mi contraseña es gatoazul", "gatoazul"),
    ("card 4111 1111 1111 1111 declined", "4111"),  # a card in groups
    ("pay with four one one one one one one one", "four one"),  # a card said in words
    ("send it to ana.perez@example.com", "ana.perez"),
    ('type "my private sentence"', "private sentence"),
    ('press "hunter2zebra" failed', "hunter2zebra"),  # a quoted value, or a button's name
    ("Inbox - code is 482913 - Mail", "482913"),  # a page title
    ("open https://x.com/reset?code=ab12cd34ef", "ab12cd34ef"),
    ("card 4 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1 declined", "4 1 1 1"),
    ("a" * 190 + " 4111 1111 1111 1111", "4111"),  # a number the 200 and 300 character limits would cut in half
]
CHANNELS = {  # where text gets into a row
    "a step failed": lambda t, x: t.event("interrupt", reason=f"press #3 failed ({x}); the rest of that turn did not run."),
    "a refusal": lambda t, x: t.event("refusal", kind="refused", reason=x),
    "a provider error": lambda t, x: t.event("provider_error", error=x),
    "a crash": lambda t, x: t.event("task_failed", error="RuntimeError at a.py:1", message=x),
    "the end of a request": lambda t, x: t.event("run_done", status="error", summary="", error=x),
    "asked back": lambda t, x: t.event("run_done", status="asked", summary=x),
    "nothing listed": lambda t, x: t.event("turn", turn=2, context="Task: Open it\nFront app: Safari", elements=0, nothing=x),
    "his request": lambda t, x: (t.event("turn", turn=1, context=f"Task: {x}\nFront app: Notes", elements=3), t.event("provider_error", error="ProviderError: x")),
    "the front app": lambda t, x: (t.event("turn", turn=1, context=f"Task: Open it\nFront app: {x}", elements=3), t.event("provider_error", error="ProviderError: x")),
    "that didn't work": lambda t, x: (t.event("turn", turn=1, context=f"Task: {x}", elements=3), t.event("run_done", status="done", summary="ok"),
                                      t.event("task_start", task_id="2"), t.event("turn", turn=1, context="Task: that didn't work", elements=3)),
}


def test_no_secret_reaches_the_list_on_any_channel(monkeypatch, capsys):
    monkeypatch.setattr(issues, "REPEAT_S", 0)
    path, old = issues.default_path(), {"at": "2026-12-14T00:00:00Z", "build": "old", "from": "engine", "kind": "step_failed", "elements": None}
    path.parent.mkdir(parents=True)
    path.write_text("".join(json.dumps({**old, "app": x, "asked": x, "why": x}) + "\n" for x, _ in SECRETS) + '{"at": "torn')  # a list an older version wrote
    path.chmod(0o644)
    issues._tidied.clear()
    for n, (fire, said) in enumerate((f, x) for f in CHANNELS.values() for x, _ in SECRETS):  # every channel with every secret
        t = tele(path.parent.parent, f"s_{n}")
        t.event("task_start", task_id="1", mode="background")
        fire(t, said)
    issues.write(path, {"at": "2026-12-15T00:00:00Z", "kind": "step_failed", "why": "x", "sent": [{"line": f"press {x}", "sent": "drive", "replied": True} for x, _ in SECRETS]})
    issues._tidy_thread.join()
    text = path.read_text().lower()
    assert text.count("\n") > 100 and stat.S_IMODE(path.stat().st_mode) == 0o600 and not [p for _, p in SECRETS if p.lower() in text]
    with path.open("a") as fh:  # the app appends its own lines, with nothing taken out
        fh.write("".join(json.dumps({**old, "app": "", "asked": "", "why": x}) + "\n" for x, _ in SECRETS))
    shown = json.dumps(listed(capsys)).lower()
    assert shown.count("an email address") and not [p for _, p in SECRETS if p.lower() in shown]


def test_an_ordinary_reason_stays_readable():
    reasons = ["press Send failed", 'press #12 (button "Send"): asks first', "3 steps failed in a row", "scroll 0 374 0 120 failed (element gone)",
               "frame 1280x831 px, 1.5 s, 2 MB", "the password field is read-only", "HTTP error code is 503", "off_target_window: blocked by another app's window"]
    for why in reasons:
        issues.write(issues.default_path(), {"at": "2026-12-15T00:00:00Z", "kind": "step_failed", "app": "Google Chrome", "asked": "scroll up a little bit higher", "why": why})
    rows = issues.load(issues.default_path())
    assert [r["why"] for r in rows] == reasons and {(r["app"], r["asked"]) for r in rows} == {("Google Chrome", "scroll up a little bit higher")}


def test_a_secret_request_keeps_only_its_kind(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(issues, "_typed_at", -1e9)
    monkeypatch.setattr(issues, "_secret", False)
    t = Telemetry(tmp_path / "runs", SimpleNamespace(now=lambda: 100.0), session_id="s_1", screen=lambda: Frame(b"\xff\xd8x\xff\xd9", 1, 1, 100.0))
    for said, echoed in (("Scroll down", "ProviderError: slow"), ("write a message to Ana saying I will be late", 'ProviderError: could not send "I will be late"'),
                         ("my password is hunter two", "ProviderError: bad input hunter two")):
        t.event("task_start", task_id="1", mode="background")
        t.event("turn", turn=1, context=f"Task: {said}\nFront app: Safari", elements=3)
        t.event("provider_error", error=echoed)
        t.event("run_done", status="error", summary="", error=echoed)
        issues._last.clear()
    ordinary, dictated, secret = issues.load(issues.default_path())[:3]
    assert (ordinary["asked"], bool(ordinary["screen"])) == ("Scroll down", True)  # an ordinary request keeps its words and its picture
    assert [(r["asked"], r["app"], r["why"], r["screen"]) for r in (dictated, secret)] == [
        ("he dictated text", "Safari", "ProviderError", ""), ("he gave a secret", "Safari", "ProviderError", "")]
    assert main(["issues", "show", next(p["id"] for p in listed(capsys) if p["asked"] == "he gave a secret")]) == 0
    out = capsys.readouterr().out
    assert "(he gave a secret)" in out and "hunter" not in out
    with pytest.raises(StopIteration):
        next(p for p in listed(capsys) if "will be late" in json.dumps(p))
