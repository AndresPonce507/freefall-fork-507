"""The Claude Code CLI process: found only when trusted, locked down, text out and nothing else.
Never the real `claude`: tests/claude_stub.py is the "CLI" (a real child process speaking stream-json)."""
import asyncio
import base64
import json
import os
import re
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from freefall.brain.opening import opening
from freefall.elements import parse_table
from freefall.providers import claude_cli, claude_plan, trusted_bin
from freefall.providers.base import STABLE_FIRST, ProviderError
from freefall.types import Frame

JPEG, JPEG2 = b"\xff\xd8jpeg", b"\xff\xd8zoom"
LOOKALIKE = json.dumps({"type": "system", "subtype": "init", "tools": ["Bash"]})


@pytest.fixture(autouse=True)
def no_installed_claude(monkeypatch):
    """A Claude CLI installed on this Mac must not be found by these tests."""
    real = trusted_bin._candidate_dirs
    monkeypatch.setattr(trusted_bin, "_candidate_dirs", lambda home: [d for d in real(home) if d.startswith(str(home))])


@pytest.fixture
def claude(tmp_path):
    """A `claude` that is the stub (its settings travel in a file, as the child gets a trimmed environment) and its log."""
    exe, settings, log = tmp_path / "bin" / "claude", tmp_path / "settings.json", tmp_path / "claude.jsonl"
    exe.parent.mkdir()
    exe.write_text(f"#!{sys.executable}\nimport json, os, runpy\nos.environ.update(json.load(open({str(settings)!r}, encoding='utf-8')))\n"
                   f"runpy.run_path({str(Path(__file__).with_name('claude_stub.py'))!r}, run_name='__main__')\n", encoding="utf-8")
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)

    def mode(value, first=False):  # a fresh start: nothing logged, nobody told to go
        for name in ("claude.jsonl", "claude.jsonl.first", "go", "go2"):
            (tmp_path / name).unlink(missing_ok=True)
        settings.write_text(json.dumps({"CLAUDE_STUB_LOG": str(log), "CLAUDE_STUB_MODE": value, "CLAUDE_STUB_FIRST": "1" if first else "",
                                        "CLAUDE_STUB_GO": str(tmp_path / "go")}), encoding="utf-8")

    def entries():
        return [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []

    def release(both=True):
        for name in ("go", "go2")[: 2 if both else 1]:
            (tmp_path / name).write_text("go")

    mode("text")
    return SimpleNamespace(exe=str(exe), mode=mode, entries=entries, release=release, sent=lambda: [e["pid"] for e in entries() if "in" in e],
                           started=lambda: [e["pid"] for e in entries() if "argv" in e])


def with_pool(claude, body, **kw):
    """Run `await body(pool)` on a pool that has its own record of how slow Claude is (unless one is handed in), then close it."""
    async def go():
        pool = claude_cli.ClaudePool(claude.exe, "claude-sonnet-5-5", "SYSTEM PROMPT", **{"pace": claude_plan.Pace(), **kw})
        try:
            return await body(pool)
        finally:
            await pool.close()

    return asyncio.run(go())


def alive(pid):
    r = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, check=False)
    return bool(r.stdout.strip()) and not r.stdout.strip().startswith("Z")


async def until(cond, seconds=5.0):
    end = time.monotonic() + seconds
    while not cond():
        assert time.monotonic() < end, "timed out"
        await asyncio.sleep(0.01)


async def chunks(turn):
    return [c async for c in turn]


def run_one(claude, **kw):
    """One request: the chunks (even when it fails), the error or None, and the turn."""
    async def body(pool):
        pool.start()
        turn, got = pool.ask("go"), []
        try:
            async for c in turn:
                got.append(c)
            return got, None, turn
        except ProviderError as exc:
            return got, exc, turn

    return with_pool(claude, body, **kw)


def make_exe(path: Path, body="#!/bin/sh\n") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)
    return path


def test_only_a_trusted_claude_is_found_and_a_planted_one_never_runs(tmp_path, monkeypatch):
    marker, home, work = tmp_path / "ran", tmp_path / "home", tmp_path / "work"
    for folder in (work, work / "bin", tmp_path / "open"):
        make_exe(folder / "claude", f"#!/bin/sh\ntouch {marker}\n")
    (tmp_path / "open").chmod(0o777)
    monkeypatch.chdir(work)
    env = {"PATH": os.pathsep.join(["", ".", "bin", str(work), str(tmp_path / "open")])}
    assert claude_cli.find_claude(None, env=env, home=tmp_path / "nobody") is None
    good = make_exe(home / ".local/bin/claude")
    assert claude_cli.find_claude(None, env=env, home=home) == str(good)
    for explicit in ("claude", "bin/claude", str(tmp_path / "open" / "claude"), str(tmp_path / "missing")):
        assert claude_cli.find_claude(SimpleNamespace(claude_bin=explicit), env=env, home=home) is None
    assert claude_cli.find_claude(SimpleNamespace(claude_bin=str(good)), env={}, home=home) == str(good)
    with pytest.raises(ProviderError):
        claude_cli.ClaudePool("claude", "claude-sonnet-5-5", "s", pace=None)
    assert not marker.exists()


def test_the_request_claude_gets_has_thinking_off(claude):
    """On Claude Code 2.1.332 MAX_THINKING_TOKENS=0 leaves `thinking: adaptive` in the request; only this switch removes it."""
    with_pool(claude, lambda pool: chunks(pool.ask("hello")))
    env = claude.entries()[0]["env"]
    assert env["CLAUDE_CODE_DISABLE_THINKING"] == "1" and env["MAX_THINKING_TOKENS"] == "0"


def test_two_asks_on_one_screen_share_their_beginning(claude):
    frame = Frame(jpeg=b"", width=128, height=96, t=0.0)
    buttons = [{"n": n, "role": "AXButton", "title": "Reply" if n < 3 else f"Item {n}", "x": 4, "y": 8 * n, "w": 30, "h": 6} for n in range(1, 11)]
    table = parse_table({"table": "t1", "frame_seq": 0, "frame": [128, 96], "elements": buttons})
    asked = [opening(words, frame, table, app="Mail")[0][1] for words in ("open the mail", "open the mail and reply to Ana")]
    with_pool(claude, lambda pool: asyncio.gather(*(chunks(pool.ask(m.content)) for m in asked)))
    first, second = (e["in"]["message"]["content"] for e in claude.entries() if "in" in e)
    assert [list(b) for b in (*first, *second)] == [["type", "text"]] * 2  # one block each, no cache mark: Claude refuses ours beside the CLI's
    (stable, rest), (again, other) = (c[0]["text"].split("\n\n", 1) for c in (first, second))
    assert stable == again and stable.startswith(STABLE_FIRST) and stable.endswith("Front app: Mail") and "Task:" not in stable
    assert [t.count("Task: open the mail") for t in (rest, other)] == [1, 1] and rest != other
    assert asked[0].record.startswith("Task: open the mail\n")  # the run record keeps its readers' shape


def test_the_child_gets_the_locked_flags_and_no_key(claude, monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL", "CLAUDE_CODE_OAUTH_TOKEN", "OPENAI_API_KEY", "FREEFALL_APP_TOKEN"):
        monkeypatch.setenv(name, "sk-fake-secret-" + name)
    monkeypatch.setenv("PATH", "/tmp/planted:" + os.environ["PATH"])

    async def body(pool):
        pool.start()
        await until(claude.started)
        assert not claude.sent()  # a standby is sent nothing
        await chunks(pool.ask("hello"))
        cwd = claude.entries()[0]["cwd"]
        assert os.listdir(cwd) == [] and os.stat(cwd).st_mode & 0o077 == 0  # an empty private folder

    with_pool(claude, body)
    argv, env = claude.entries()[0]["argv"], claude.entries()[0]["env"]
    assert {"-p", "--verbose", "--include-partial-messages", "--safe-mode", "--disable-slash-commands", "--strict-mcp-config",
            "--no-session-persistence", "--include-hook-events"} <= set(argv) and not {"--bare", "--dangerously-skip-permissions"} & set(argv)
    for flag, value in (("--input-format", "stream-json"), ("--output-format", "stream-json"), ("--tools", ""), ("--model", "claude-sonnet-5-5"),
                        ("--effort", "low"), ("--system-prompt", "SYSTEM PROMPT"), ("--permission-mode", "dontAsk"),
                        ("--settings", '{"alwaysThinkingEnabled":false}')):
        assert argv[argv.index(flag) + 1] == value, flag
    assert not [k for k in env if k.startswith(("ANTHROPIC_", "OPENAI_", "CLAUDE_CODE", "FREEFALL_")) and k not in ("CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC", "CLAUDE_CODE_DISABLE_THINKING")]
    assert env["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"] == "1" and "sk-fake" not in json.dumps(env)
    assert all(os.path.isabs(p) for p in env["PATH"].split(os.pathsep)) and "/tmp/planted" not in env["PATH"]
    for mode, expected in (("text", "claude"), ("api-key", "api-key"), ("signed-out", "signed-out")):
        claude.mode(mode)
        assert claude_cli.login_status(claude.exe) == expected
    assert claude_cli.login_status(claude.exe + "-missing") == "unknown"


def test_text_arrives_in_order_an_image_goes_inline_and_a_block_end_completes_the_line(claude):
    claude.mode("split")

    async def two(pool):
        pool.start()
        a = pool.ask("one", [JPEG, JPEG2])
        return await asyncio.gather(chunks(a), chunks(pool.ask("two"))), a  # two requests at once

    (one, two_), turn = with_pool(claude, two)
    assert one == ["a → b ", "got ", "one", "\n", LOOKALIKE] and "".join(two_) == "a → b got two\n" + LOOKALIKE
    sent = {e["in"]["message"]["content"][-1]["text"]: e["in"]["message"]["content"] for e in claude.entries() if "in" in e}
    assert [b["source"]["data"] for b in sent["one"][:2]] == [base64.b64encode(x).decode() for x in (JPEG, JPEG2)]
    assert [b["type"] for b in sent["one"]] == ["image", "image", "text"] and len(sent["two"]) == 1 and (turn.input_tokens, turn.output_tokens) == (20, 7)

    def paused(mode, early):  # the first piece comes while the process is still working
        async def body(pool):
            it = pool.ask("x").__aiter__()
            first = [await anext(it) for _ in range(early)]
            claude.release(both=False)
            return first, [c async for c in it]

        claude.mode(mode)
        return with_pool(claude, body)

    assert paused("held", 1) == (["first "], ["second"])
    assert paused("blocks", 2) == (["press cmd+s", "\n"], ["press x\n"])  # a block ends mid-line: complete at once, not joined to the next


def test_a_tool_a_server_or_a_key_in_the_first_event_stops_it(claude):
    for mode in ("tool-init", "mcp-init", "key-init", "proxy-init", "skills-init", "slash-init", "text-first", "tool-use", "assistant-tool", "hook",
                 "late-init", "old-init"):  # old-init: no newer fields, so it cannot be proven locked down
        claude.mode(mode)
        got, err, _ = run_one(claude)
        assert ("needs an update" if mode == "old-init" else "Freefall stopped Claude") in str(err) and not alive(claude.sent()[-1]), mode
        assert got == (["ok\n"] if mode == "late-init" else []), mode


def test_stop_kills_within_100_ms_twice_or_early_is_fine_and_closing_leaves_no_process(claude):
    claude.mode("drip")  # ignores SIGTERM, SIGINT and SIGHUP and never stops talking

    async def stop(pool):
        turn = pool.ask("x")
        it = turn.__aiter__()
        await anext(it)
        begin = time.monotonic()
        await turn.cancel()
        took = time.monotonic() - begin
        await turn.cancel()
        await pool.ask("y").cancel()  # before its process is even up
        return took, not alive(claude.sent()[0]), [c async for c in it]

    took, gone, rest = with_pool(claude, stop)
    assert took < 0.1 and gone and rest == []

    async def close(pool):
        pool.start()
        tasks = [asyncio.ensure_future(chunks(pool.ask(t))) for t in ("a", "b")]
        await until(lambda: len(claude.sent()) == 2)
        await pool.close()
        with pytest.raises(ProviderError):
            pool.ask("late")
        pool.start()
        assert pool._rest is None  # a closed pool arms no timer
        await asyncio.sleep(0.3)  # a process that was still starting
        assert all(isinstance(r, ProviderError) and "turned" in str(r) for r in await asyncio.gather(*tasks, return_exceptions=True))

    claude.mode("drip")
    with_pool(claude, close)
    assert not [p for p in claude.started() if alive(p)]


def test_silence_death_offline_signed_out_and_a_limit_each_end_in_one_plain_sentence(claude, monkeypatch):
    monkeypatch.setattr(claude_cli, "FIRST_TEXT_S", 0.5)
    monkeypatch.setattr(claude_cli, "TOTAL_S", 2.0)
    monkeypatch.setattr(claude_cli, "RETRY_S", 0.3)  # the wait after one retry with no status
    for mode, words in (("silent", "too long"), ("hang", "too long"), ("drip", "too long"), ("die", "stopped"), ("die-mid", "stopped"), ("error", "limit"),
                        ("retry-offline", "internet"), ("retry-offline-2", "internet"), ("retry-401", "not signed in"), ("retry-429", "limit"),
                        ("renew-401", None), ("old", "stopped")):  # one renewal of the sign-in is waited out; an old Claude that exits at once
        claude.mode(mode)
        begin = time.monotonic()
        got, err, _ = run_one(claude)
        assert (words in str(err) and "sk-ant" not in str(err)) if words else err is None, mode
        assert bool(got) == (mode in ("drip", "die-mid", "renew-401")) and (mode == "drip" or time.monotonic() - begin < 1.5), mode  # not the 20 s rule
        assert not [p for p in claude.started() if alive(p)] and not set(claude.started()) & trusted_bin._LIVE_PIDS, mode  # none left running or listed


def test_a_blip_that_heals_finishes_the_answer_and_the_sentences_say_what_still_works(claude, monkeypatch):
    monkeypatch.setattr(claude_cli, "RETRY_S", 0.3)
    claude.mode("blip")

    async def body(pool):
        pool.start()
        got = []
        async for c in pool.ask("go"):
            got.append(c)
            if len(got) == 8:  # the stream ran past the wait after one retry
                return got

    assert len(with_pool(claude, body)) == 8
    assert all("Open, scroll, go to and type still work." in s for s in (claude_cli._OFFLINE, claude_cli._LIMIT))


def test_claude_children_killed_on_exit(tmp_path):
    sleeper = subprocess.Popen(["sleep", "60"], env={"PATH": "/bin:/usr/bin"})
    script = ("import sys, types; sys.modules['freefall.providers.chatgpt'] = None\n"  # no Codex module around
              "from freefall.providers import claude_cli\n"
              "claude_cli._Child(types.SimpleNamespace(pid=int(sys.argv[1]), returncode=None))\n")
    try:
        env = {**os.environ, "PYTHONPATH": str(Path(claude_cli.__file__).parents[2])}  # this tree, not an installed copy
        done = subprocess.run([sys.executable, "-c", script, str(sleeper.pid)], check=False, cwd=tmp_path, timeout=30, capture_output=True, env=env)
        assert done.returncode == 0 and sleeper.wait(timeout=10) == -signal.SIGTERM, done.stderr
    finally:
        sleeper.kill()


def test_freefalls_own_folder_is_used_once_signed_in_and_never_given_up_for_the_other_account(claude, tmp_path):
    home = tmp_path / "home"
    folder, moved = home / ".freefall" / "claude", tmp_path / "moved"

    def own():
        return claude_cli.config_dir(home)

    claude.mode("auth-hang")  # a check, if one ran, would hang
    assert own() is None  # no folder: this Mac's usual sign-in
    folder.mkdir(parents=True, mode=0o700)
    assert own() is None  # never signed in there: the same
    (folder / ".claude.json").write_text("{}", encoding="utf-8")
    assert own() == str(folder)
    bad = [lambda: folder.chmod(0o750), lambda: (folder / "settings.json").write_text('{"env": {"A": "b"}}', encoding="utf-8"),
           lambda: (folder / "settings.local.json").write_text("not json", encoding="utf-8")]
    for spoil, fix in zip(bad, [lambda: folder.chmod(0o700), lambda: (folder / "settings.json").unlink(), lambda: (folder / "settings.local.json").unlink()]):
        spoil()
        with pytest.raises(ProviderError, match="not safe"):  # there but not safe: never the other account
            own()
        fix()
    for link in (folder, home / ".freefall"):  # a link to somewhere else, the folder or the one above it
        link.rename(moved)
        link.symlink_to(moved)
        with pytest.raises(ProviderError, match="not safe"):
            own()
        link.unlink()
        moved.rename(link)
    claude.mode("text")
    run_one(claude, config_dir=str(folder))
    run_one(claude)
    spawned = [e["env"].get("CLAUDE_CONFIG_DIR") for e in claude.entries() if e.get("argv", [""])[0] == "-p"]
    assert spawned[0] == str(folder) and spawned[-1] is None  # his usual sign-in is the default


def test_a_run_out_sign_in_is_one_plain_sentence_that_sends_him_to_settings_and_no_sentence_holds_a_command(claude, tmp_path):
    claude.mode("retry-401")
    _, err, _ = run_one(claude, config_dir=str(tmp_path))
    assert str(err) == "Freefall's Claude sign-in has run out. Open Freefall > Settings > Models and press Sign in."
    assert len(claude.sent()) == 1  # no request went to the other account
    seen = [claude_cli._signed_out(None), claude_cli._plain("Please run /login"), claude_cli._plain("x", "/f"), claude_cli._plain("usage limit, resets 3pm"),
            claude_cli._GONE, claude_cli._STOPPED, claude_cli._OFF, claude_cli._OFFLINE, claude_cli._LIMIT, claude_plan.NOT_FOUND]
    assert "resets at 3pm" in seen[3]
    assert not [s for s in seen if re.search(r"[`~/]|Terminal|claude \w+ ", s)], seen


def test_a_silent_request_goes_to_one_more_process_the_first_text_wins_and_the_loser_dies(claude, monkeypatch, caplog):
    claude.mode("text", first=True)  # the first process stays silent
    got, err, _ = run_one(claude, hedge_s=0.3, size=1)
    assert err is None and got == ["got ", "go", "\n", LOOKALIKE] and len(set(claude.sent())) == 2
    for mode in ("text", "retry-429"):  # it answers at once, or is refused: no second try, whatever the wait
        claude.mode(mode)
        _, err, _ = run_one(claude, hedge_s=1.5)
        assert len(claude.sent()) == 1 and bool(err) == (mode != "text")

    def both(mode, finish):  # the first stays silent until released, the second is `mode`
        async def body(pool):
            turn = pool.ask("go")
            await until(lambda: len(claude.sent()) == 2)
            return await finish(turn)

        claude.mode(mode, first=True)
        return with_pool(claude, body, hedge_s=0.3, size=1)

    async def win(turn):  # the second never stops talking: only the win can have ended the first
        it = turn.__aiter__()
        got = [await anext(it)]
        await until(lambda: not alive(claude.sent()[0]), 0.3)
        claude.release(both=False)  # the silent one now says LATE: a killed one cannot
        return "".join(got + [await anext(it) for _ in range(3)])

    async def failed(turn):
        await until(lambda: not alive(claude.sent()[1]), 0.3)  # the second failed its check
        claude.release(both=False)
        return "".join(await chunks(turn))

    heard = both("drip", win)
    assert "LATE" not in heard and "tick" in heard
    for second in ("tool-init", "key-init", "text-first", "hook"):
        assert both(second, failed) == "LATE\n", second
    assert "second process was dropped" in caplog.text  # and it is said
    monkeypatch.setattr(claude_cli, "FIRST_TEXT_S", 0.8)
    claude.mode("tool-init", first=True)  # both fail: his reason is the first's, not the second's
    got, err, _ = run_one(claude, hedge_s=0.3)
    assert got == [] and "too long" in str(err)


def test_waiting_processes_end_after_the_rest_and_come_back_on_the_next_use(claude):
    async def body(pool):
        async def resting():
            pids = [c.proc.pid for c in await asyncio.gather(*pool._standby)]
            await until(lambda: pool._rest is None and not any(alive(p) for p in pids) and not pool._standby)  # no timer is left either

        pool.start()
        await resting()
        pool.start()  # warm again
        got = (await chunks(pool.ask("one")))[1], len(pool._standby)
        await resting()
        return got, (await chunks(pool.ask("two")))[1]  # a request with none waiting starts one

    assert with_pool(claude, body, rest_s=0.2) == (("one", 2), "two")


def test_ten_slow_requests_send_at_most_twelve_counted_from_when_the_process_has_the_request(claude):
    pace = claude_plan.Pace()
    pace.times.extend([0.3] * 20)
    assert pace.wait(1.8) == 1.8  # fast requests: the base wait
    pace.times.extend([4.0] * 20)
    assert pace.wait(1.8) == 6.0  # 1.5 times the middle of the last 20

    async def cold(pool):
        real = pool._spawn

        async def slow_start():
            await asyncio.sleep(1.2)  # the first request after a rest: its process starts cold
            return await real()

        pool._spawn = slow_start
        await chunks(pool.ask("x"))

    with_pool(claude, cold, hedge_s=1.0)
    assert len(claude.sent()) == 1  # the cold start is not slowness at the server
    claude.mode("gated")  # every process is healthy and the server is slow for all of them

    async def slow(a):
        b = claude_cli.ClaudePool(claude.exe, "claude-sonnet-5-5", "OTHER PROMPT", hedge_s=0.05, size=1, pace=a._pace)  # two prompts, one budget
        turns = [pool.ask(str(i)) for i in range(5) for pool in (a, b)]
        await until(lambda: len(claude.sent()) >= 12, seconds=20)
        await asyncio.sleep(0.3)
        n = len(claude.sent())
        claude.release()
        await asyncio.gather(*map(chunks, turns))
        await b.close()
        return n

    assert with_pool(claude, slow, hedge_s=0.05, size=1) == 12


def test_the_loser_never_ends_the_winners_answer_whatever_the_order_of_their_first_words(claude):
    claude.mode("gated")

    async def body(pool):
        turn = pool.ask("go")
        await until(lambda: len(claude.sent()) == 2)
        await asyncio.sleep(0.3)  # both are past init
        claude.release(both=False)
        time.sleep(0.2)  # noqa: ASYNC251  both first words wait when the loop looks again (Python 3.11 gives the line, not the cancel)
        await until(lambda: sum(map(alive, claude.sent())) <= 1)  # the loser is dead
        claude.release()  # now the winner says the rest
        return "".join(await chunks(turn))

    assert with_pool(claude, body, hedge_s=0.1, size=1) == "press cmd+s\n"


def test_a_second_process_that_finishes_starting_as_its_try_is_cancelled_is_not_left_running(claude):
    async def body(pool):
        spawn = asyncio.get_running_loop().create_future()
        turn = pool.ask("go")
        pool._take = lambda: spawn  # the second try gets a spawn we finish by hand
        await until(lambda: len(turn._tries) == 2)
        await asyncio.sleep(0.05)
        child = await pool._spawn()
        spawn.set_result(child)
        turn._tries[1].cancel()  # the cancel lands in the same loop turn as the spawn
        claude.release(both=False)
        got = await chunks(turn)
        await asyncio.sleep(0.3)
        return got, alive(child.proc.pid)

    claude.mode("text", first=True)  # the first stays silent: the second try starts
    assert with_pool(claude, body, hedge_s=0.1, size=1) == (["LATE\n"], False)
