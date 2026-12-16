import fcntl
import json
import os
import stat
import time
from types import SimpleNamespace

from freefall import issues, records
from freefall.cli import main
from freefall.clock import ActionTiming
from freefall.commands import quote
from freefall.issues_clean import request_kind, shown_title
from freefall.recipes import Recipes
from freefall.telemetry import Telemetry, read_run

SECRETS = [  # what is said or echoed, and the piece that must never be in a record
    ("used sk-ant-api03-abcdefghijklmnopqrstuvwxyz", "abcdefghijklm"),
    ("the password is correct horse battery", "horse"),  # a password of ordinary words
    ("mi contraseña es gatoazul", "gatoazul"),
    ("card 4111 1111 1111 1111 declined", "4111"),
    ("pay with four one one one one one one one", "four one"),
    ("tell Ana I will see her at the market, type it in", "the market"),  # a dictated sentence
    ("Inbox - code is 482913 - Mail", "482913"),  # a page title
    ("open https://x.com/reset?code=ab12cd34ef", "ab12cd34ef"),
]


def events(x):  # every event the engine writes, with the text in every field it can be in
    cmd = f"type in \"Message\" {quote(x)}"
    context = f"Task: {x}\nHeld modifiers: none\n#3 textfield \"Message\" = {quote(x)} @1,2\n#4 button \"Send\" @3,4\nFront app: {x}\nConfirmed commands: {cmd}"
    return [("turn", {"context": context, "elements": 2}), ("turn_done", {"text": f"{cmd}\nsay {quote(x)}\n", "prose": [x]}),
            ("timing", {"command": cmd, "extra": {"verdict": "ok", "error": x}}), ("interrupt", {"reason": f"{cmd} failed ({x}); the rest of that turn did not run."}),
            ("refusal", {"kind": "refused", "reason": x}), ("provider_error", {"error": x}), ("provider_retry", {"error": x}),
            ("run_done", {"status": "error", "summary": x, "error": x}), ("asked", {"said": x}), ("task_failed", {"error": "RuntimeError at a.py:1", "message": x}),
            ("rejected", {"raw": cmd, "reason": x}), ("decision", {"answers": [{"text": x}]}), ("point", {"instruction": x, "detail": x}), ("later_event", {"note": x})]


def tele(tmp_path, name="s_" + "1" * 32, issues=None):
    return Telemetry(tmp_path / "runs", SimpleNamespace(now=lambda: 100.0), session_id=name, issues=issues)


def old(path, age_days=20, text=""):
    path.write_text(text)
    when = time.time() - age_days * 86400
    os.utime(path, (when, when))
    return path


def test_no_secret_reaches_a_run_record_on_any_event(tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()
    raw = "".join(json.dumps({"t": 1, "type": "turn", "context": f"Task: {x}"}) + "\n" for x, _ in SECRETS) + '{"t": 2, "type": "interrupt", "reason": "type \\"hunter'
    done, busy = old(runs / f"s_{'a' * 32}.jsonl", 5, raw), old(runs / f"s_{'b' * 32}.jsonl", 5, raw)  # one an older version wrote, one another engine has open
    fd = os.open(busy, os.O_RDONLY)
    fcntl.flock(fd, fcntl.LOCK_SH)
    t = tele(tmp_path)
    for n, (x, _) in enumerate(SECRETS):  # every event with every secret, as a request that says it and as one that does not
        t.event("task_start", task_id=str(n), mode="background")
        for type_, fields in events(x):
            t.event(type_, **fields)
    t.event("task_start", task_id="q", mode="background")  # a draft that a text box shows as its name, steps the model wrote as list items
    t.event("turn", turn=1, context='Task: reply to Ana\n#2 textarea "see you at the market tomorrow morning" @1,2', elements=1)
    t.event("turn_done", turn=1, text='1. type "my draft for Ana"\n- type in "Message" "second draft"\n')
    big = "\n".join(f'#{i % 150} button "Row {i % 100}" @1,2' for i in range(8000)) + "\nFront app: card 5500 0000 0000 0004"  # a context of 200 kB
    t.event("turn", turn=1, context=big, elements=8000)
    t.event("task_start", task_id="p", mode="background")  # his words in two utterances, then everything that followed
    t.event("turn", turn=1, context="Task: here comes my password\nUser said (latest last): here comes my password | hunter two", elements=1)
    t.event("turn_done", turn=1, text='type "hunter two"\n', prose=["I typed hunter two"], ttft_ms=7)
    t.event("timing", t=1.5, command='type "hunter two"', extra={"verdict": "ok", "error": "echo hunter two"})
    t.event("run_done", status="error", summary="", error="echo hunter two")
    records._thread.join()
    text = t.path.read_text().lower()
    assert [p for _, p in SECRETS if p.lower() in text] == [] and "hunter" not in text and "5500 0000" not in text
    assert not [w for w in ("market tomorrow", "draft for ana", "second draft") if w in text]
    kept = [e for e in read_run(t.path) if e["type"] in ("turn_done", "timing", "run_done")][-3:]
    assert kept[0]["text"].strip() == 'type "…" (10 characters)' and kept[1]["extra"]["verdict"] == "ok" and kept[1]["t"] == 1.5
    assert kept[2]["status"] == "error" and "Task: (he gave a secret)" in [e for e in read_run(t.path) if e["type"] == "turn"][-1]["context"]
    cleaned = done.read_text().lower()
    assert [p for _, p in SECRETS if p.lower() in cleaned] == [] and "hunter" not in cleaned and cleaned.count("\n") == len(SECRETS)  # the torn last line is gone
    assert stat.S_IMODE(done.stat().st_mode) == 0o600 and busy.read_text() == raw  # the open one is left alone, whole
    os.close(fd)


def test_an_ordinary_request_stays_readable_in_its_record(tmp_path, capsys):
    t = tele(tmp_path)
    t.event("task_start", task_id="1", mode="background")
    context = ('Task: scroll down in Google Chrome\nHeld modifiers: none\n#1 link "Inbox - Gmail - Google Chrome now" @5,6\n#2 textfield "Message" = "hello there Ana" @1,2\n'
               '#3 textfield "To" = "" @3,4\nConfirmed commands: press "Send"; type in "Message" "hello there Ana"; scroll down\nFront app: Google Chrome')
    t.event("turn", turn=1, frame_seq=4, context=context, elements=3)
    t.event("turn_done", turn=1, text='press "Send"\ntype in "Message" "hello there Ana"\nscroll down\n', ttft_ms=1)
    t.event("timing", **{**ActionTiming(1, 1, "scroll 0 374 0 120", 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8).to_dict(), "extra": {"verdict": "ok"}})
    t.event("run_done", status="done", summary="Scrolled the page.", error=None)
    seen = {e["type"]: e for e in read_run(t.path)}
    assert seen["turn"]["context"] == context.replace('"hello there Ana" @1', '"…" (15 characters) @1').replace('"Message" "hello there Ana"', '"Message" "…" (15 characters)')
    assert seen["turn_done"]["text"] == 'press "Send"\ntype in "Message" "…" (15 characters)\nscroll down\n'
    assert (seen["timing"]["command"], seen["timing"]["extra"], seen["run_done"]["summary"]) == ("scroll 0 374 0 120", {"verdict": "ok"}, "Scrolled the page.")
    assert "hello there" not in t.path.read_text() and main(["replay", str(t.path)]) == 0 and "Scrolled the page." in capsys.readouterr().out


def test_old_records_go_after_two_weeks(tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()
    name = lambda n: runs / f"s_{str(n) * 32}.jsonl"
    for n, days in enumerate((30, 29, 28, 27, 20, 3, 2), 1):  # the newest five stay, whatever their age
        old(name(n), days)
    outside = old(tmp_path / "issues.jsonl", 60)
    notes, link, folder = old(runs / "notes.jsonl", 60), runs / f"s_{'9' * 32}.jsonl", runs / "s_archive.jsonl"
    link.symlink_to(outside)
    os.utime(link, (1, 1), follow_symlinks=False)
    folder.mkdir()
    tele(tmp_path, f"s_{'f' * 32}")
    records._thread.join()
    assert sorted(p.name for p in runs.iterdir()) == sorted([name(n).name for n in (4, 5, 6, 7)] + [f"s_{'f' * 32}.jsonl", notes.name, link.name, folder.name])  # its own is one of the five
    assert outside.exists() and notes.exists()


def test_a_record_is_never_readable_by_others(tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir(mode=0o755)
    runs.chmod(0o755)
    earlier = old(runs / f"s_{'c' * 32}.jsonl", 1, '{"t": 1, "type": "run_done"}\n')
    earlier.chmod(0o644)
    t = tele(tmp_path)
    t.event("run_done", status="done")
    records._thread.join()
    modes = {p.name: stat.S_IMODE(p.stat().st_mode) for p in runs.iterdir()}
    assert modes == {earlier.name: 0o600, t.path.name: 0o600} and stat.S_IMODE(runs.stat().st_mode) == 0o700


def test_a_secret_stays_out_of_the_app_history_the_recipes_and_the_list(tmp_path, monkeypatch):
    monkeypatch.setattr(issues, "REPEAT_S", 0)
    assert "hunter" not in shown_title("my password is hunter two, type it in") and "gatoazul" not in shown_title("enter my password gatoazul")
    assert shown_title("open Notes and make a new note") == "open Notes and make a new note"  # an ordinary request stays as said
    path = tmp_path / "recipes.json"
    path.write_text(json.dumps([{"app": "notes", "text": f"open notes {x}", "lines": ['open "Notes"']} for x in ("my password is hunter", "please")]))
    recipes = Recipes(path)  # the one that gave a secret is gone from the file, and never learned again
    assert (recipes.find("open notes please", "Notes"), "hunter" in path.read_text(), recipes.learn("my password is hunter", "Notes", ['open "Notes"'])) == (('open "Notes"',), False, False)
    t = tele(tmp_path)
    t.event("task_start", task_id="1", mode="background")
    t.event("turn", turn=1, context="Task: my password is Hunter2!zebra, type it in\nFront app: Safari", elements=3)  # not a shape any rule knows, only what he gave
    t.event("refusal", kind="refused", reason="blocked text Hunter2!zebra")
    t.event("task_start", task_id="2", mode="background")
    t.event("turn", turn=1, context="Task: Open Notes\nFront app: Safari", elements=3)
    t.event("provider_error", error="ProviderError: bad ya29.a0AfH6SMBxxxxxxxxxxxx")
    assert not [x for x in ("zebra", "a0AfH6SMB") if x in issues.default_path().read_text() + t.path.read_text()]


def test_a_bare_card_number_or_a_password_said_first_is_kept_nowhere(tmp_path, monkeypatch):
    monkeypatch.setattr(issues, "REPEAT_S", 0)
    for n, (said, piece) in enumerate([("pay with card 4111111111111111", "4111"), ("pay with 4111 1111 1111 1111", "4111"), ("enter Hunter2zebra as the password", "Hunter2zebra"),
                                       ("use Hunter2zebra as my password", "Hunter2zebra"), ("pon Hunter2zebra como contraseña", "Hunter2zebra"), ("Hunter2zebra es mi contraseña", "Hunter2zebra"),
                                       ("Hunter2zebra is my password", "Hunter2zebra"), ("use correct horse as the password", "horse"),
                                       ("the password is on the desk", "desk")]):  # the last: no way to tell a password from a place, so it is kept as one
        t, kept = tele(tmp_path, f"s_{n:032}", tmp_path / f"list{n}.jsonl"), tmp_path / f"list{n}.jsonl"
        t.event("task_start", task_id="1", mode="background")
        for type_, fields in events(said):
            t.event(type_, **fields)
        records._thread.join()
        assert piece.lower() not in (t.path.read_text() + kept.read_text() + shown_title(said)).lower() and not Recipes(tmp_path / f"r{n}.json").learn(said, "Notes", ['open "Notes"']), said
    for ordinary in ("open the password settings", "reset my password", "what is my password", "call 6123 4567", "call 6123456789012", "find order 4111111111111112"):  # 13 digits that are no card
        assert request_kind(ordinary) == "", ordinary


def test_a_list_path_that_is_a_folder_costs_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(issues, "_secret", False)
    monkeypatch.setattr(issues, "_typed_at", -1e9)
    locked = tmp_path / "locked.jsonl"
    locked.write_text("")
    locked.chmod(0)  # a file he cannot read or write is as useless as a folder
    asked = []
    for path in (tmp_path / "issues.jsonl", locked):
        path.mkdir() if path.name == "issues.jsonl" else None
        w = issues.Watcher(path, "r", screen=lambda: asked.append("screen"))
        for type_, fields in (("task_start", {}), ("turn", {"context": "Task: Open Notes\nFront app: Notes", "elements": 3}), ("refusal", {"kind": "refused", "reason": "x"}), ("run_done", {"status": "error", "error": "y"})):
            w.observe({"t": 1.0, "type": type_, **fields})
    locked.chmod(0o600)
    assert asked == [] and sorted(p.name for p in tmp_path.iterdir()) == ["issues.jsonl", "locked.jsonl"]
