"""`claude-plan:` provider, coded to contract C2 with a fake pool: no Claude, no model, no claude_cli import."""
import asyncio
import shutil
from typing import ClassVar

import pytest

from freefall.cli import claude_plan_check, main
from freefall.config import Config
from freefall.providers import claude_plan, get_provider
from freefall.providers.base import Message, ProviderError
from freefall.types import Frame

MSGS = [Message("system", "sys A"), Message("user", "open a tab")]
FRAME = Frame(b"jpg", 4, 2, 0.0)


class FakeTurn:
    def __init__(self, items):
        self.items, self.cancelled, self.input_tokens, self.output_tokens = items, False, 12, 4

    async def __aiter__(self):
        for item in self.items:
            if isinstance(item, Exception):
                raise item
            if item is None:
                await asyncio.Event().wait()  # Claude goes quiet
            yield item

    async def cancel(self):
        self.cancelled = True


class FakePool:
    made: ClassVar[list] = []
    script: ClassVar[list] = []

    def __init__(self, claude, model, system, *, size=2, config_dir=None, pace=None):
        self.config_dir, self.args, self.started, self.closed, self.asked, self.turns = config_dir, (claude, model, system), False, False, [], []
        FakePool.made.append(self)

    def start(self):
        self.started = True

    def ask(self, text, images=()):
        self.asked.append((text, list(images)))
        self.turns.append(FakeTurn(list(FakePool.script)))
        return self.turns[-1]

    async def close(self):
        self.closed = True


@pytest.fixture(autouse=True)
def fresh():
    FakePool.made, FakePool.script = [], ["ok\n"]
    yield
    asyncio.run(claude_plan.close_all())


def provider(model="", sign_in=lambda: None):
    return claude_plan.ClaudePlanProvider(model, Config(), find=lambda cfg: "/fake/claude", pool_factory=FakePool, sign_in=sign_in)


async def drain(p, messages=MSGS, **kw):
    return [c async for c in p.stream(messages, **kw)]


def sys_msgs(name):
    return [Message("system", name), Message("user", "x")]


def test_claude_plan_resolves_with_sonnet_by_default():
    p = get_provider("claude-plan:", Config())  # builds without the Claude module or a Claude install
    assert p.name == "claude-plan:claude-sonnet-5-5" and p.supports_images and p.coordinate_space == "pixels"
    assert get_provider("claude-plan:claude-haiku-5-5", Config()).name == "claude-plan:claude-haiku-5-5"
    with pytest.raises(ProviderError, match="find Claude"):  # missing CLI: plain words, only when used
        asyncio.run(drain(claude_plan.ClaudePlanProvider("", Config(), find=lambda cfg: None)))


def test_text_and_timing_pass_through_in_order():
    FakePool.script = ["press ", "cmd+t\n", 'done "x"\n']
    p = provider()
    crop = Frame(b"crop", 640, 400, 0.0, label="inspect (0, 0, 160, 100)")
    assert asyncio.run(drain(p, images=[FRAME, crop])) == FakePool.script  # the whole screen first, then the zoom
    assert FakePool.made[0].args == ("/fake/claude", "claude-sonnet-5-5", "sys A")
    assert FakePool.made[0].asked == [("open a tab", [b"jpg", b"crop"])]
    t = p.timing
    assert t.headers_at and t.first_token_at and t.done_at and (t.input_tokens, t.output_tokens) == (12, 4)
    FakePool.script = ["press cmd+t\n", ProviderError("Claude stopped: signed out")]  # dies halfway through
    got: list[str] = []

    async def halfway():
        async for c in p.stream(MSGS):
            got.append(c)

    with pytest.raises(ProviderError, match="signed out"):
        asyncio.run(halfway())
    assert got == ["press cmd+t\n"] and FakePool.made[0].turns[-1].cancelled


def test_closing_the_stream_cancels_the_turn_and_a_long_answer_stops_at_a_line_end():
    async def go():
        FakePool.script = ["press cmd+t\n", None]
        p = provider()
        agen = p.stream(MSGS)
        assert await agen.__anext__() == "press cmd+t\n"
        await agen.aclose()  # he turned it off while an answer was arriving
        FakePool.script = [None]
        task = asyncio.create_task(drain(p))  # closed before the first text
        await asyncio.sleep(0.05)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        FakePool.script = ["aaa\n", "bbbbbbbb\n", "never read\n"]  # no max_tokens flag: stop reading at the length
        assert await drain(p, max_tokens=2) == ["aaa\n", "bbbbbbbb\n"]
        FakePool.script = ["aaaaaaaaa", " tail\nnext\n"]  # but never cut a line off halfway
        assert await drain(p, max_tokens=2) == ["aaaaaaaaa", " tail\n"]
        return FakePool.made[0].turns

    assert [t.cancelled for t in asyncio.run(go())] == [True] * 4


def test_one_pool_per_prompt_at_most_four_and_a_busy_one_is_never_closed():
    async def gone(task):
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def go():
        FakePool.script = [None]
        p = provider()
        quiet = [asyncio.create_task(drain(p, sys_msgs(n))) for n in "AABCD"]  # two requests share pool A, Claude is silent
        await asyncio.sleep(0.01)
        assert len(FakePool.made) == 4 and FakePool.made[0].started and len(FakePool.made[0].asked) == 2
        FakePool.script = ["ok\n"]
        assert await drain(p, sys_msgs("E")) == ["ok\n"]  # a fifth prompt with all four busy: not refused
        await asyncio.sleep(0)
        assert [pl.closed for pl in FakePool.made] == [False] * 4 + [True]  # the extra one closed once idle
        for last, name in ((0, "F"), (1, "G")):
            await gone(quiet[last])
            await drain(p, sys_msgs(name))
            await asyncio.sleep(0)
            assert FakePool.made[0].closed == bool(last)  # A stays while its second request runs, then the oldest idle goes
        await claude_plan.close_all()
        assert all(pl.closed for pl in FakePool.made)
        await asyncio.gather(*map(gone, quiet))

    asyncio.run(go())


def test_doctor_names_each_sign_in_state_in_plain_words():
    words = {"claude": "signed in with your Claude plan", "api-key": "API key (not a Claude plan)",
             "signed-out": "not signed in", "unknown": "sign-in state unknown"}
    cfg = Config(provider="claude-plan:")
    for state, text in words.items():
        line, fix = claude_plan_check(cfg, find=lambda c: "/x/claude", status=lambda c, f=None, s=state: s, own=lambda: None)
        assert text in line and "selected" in line and "this Mac's sign-in" in line
        assert (fix is not None) == (state != "claude") and (not fix or "claude auth login" in fix)
    own = "/home/x/.freefall/claude"  # his own folder is signed in: that is the sign-in used, and no more is said
    line, fix = claude_plan_check(cfg, find=lambda c: "/x/claude", status=lambda c, f=None: "claude", own=lambda: own)
    assert "Freefall's own sign-in" in line and "signed in with your Claude plan" in line and own not in line and fix is None
    line, fix = claude_plan_check(Config(provider="fake:demo"), find=lambda c: None, status=lambda c: "")
    assert "not found" in line and fix is None  # optional while another model is picked
    assert "Install it yourself" in claude_plan_check(cfg, find=lambda c: None, status=lambda c: "")[1]


def test_doctor_says_claude_signed_out_in_plain_words(monkeypatch, capsys):
    from freefall import cli
    from freefall.capture import displays
    from freefall.providers import claude_cli

    for mod, name, value in ((cli, "_perm_checks", list), (cli, "_port_open", lambda *a: False), (displays, "list_displays", list),
                             (claude_cli, "find_claude", lambda cfg: "/x/claude"), (claude_cli, "config_dir", lambda *a: None),
                             (claude_cli, "login_status", lambda *a: "signed-out")):
        monkeypatch.setattr(mod, name, value)
    assert main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "To fix (1):" in out and "not signed in" in out and "claude auth login" in out
    assert not [w for w in ("API key", "OpenRouter", "ChatGPT", "Ollama", "Codex") if w in out]


def test_a_cloned_repo_config_cannot_choose_the_claude_binary(tmp_path, monkeypatch, capsys):
    from freefall import config

    monkeypatch.setattr(config, "CONFIG_PATHS", [tmp_path / "none.toml", config.CWD_CONFIG])
    (tmp_path / "repo").mkdir()
    monkeypatch.chdir(tmp_path / "repo")
    (tmp_path / "repo/freefall.toml").write_text('claude_bin = "/tmp/planted/claude"\nmax_turns = 3\n', encoding="utf-8")
    cfg = config.load_config()
    assert cfg.claude_bin == "" and cfg.max_turns == 3  # harmless settings still apply
    assert "claude_bin" in capsys.readouterr().err
    assert config.load_config(tmp_path / "repo/freefall.toml").claude_bin == "/tmp/planted/claude"  # explicit --config


def _own(home):
    folder = home / ".freefall" / "claude"
    folder.mkdir(parents=True, mode=0o700)
    return folder


def test_the_folder_decides_so_a_request_never_waits_for_a_check_and_signing_in_needs_no_restart(tmp_path, monkeypatch):
    from freefall.providers import claude_cli

    def no_process(*a, **k):
        raise AssertionError("a check ran")

    monkeypatch.setattr(claude_cli.subprocess, "run", no_process)
    p = provider(sign_in=lambda: claude_cli.config_dir(tmp_path))

    async def go():
        await drain(p)  # no folder: this Mac's usual sign-in
        folder = _own(tmp_path)
        await drain(p)  # an empty folder: the same
        (folder / ".claude.json").write_text("{}", encoding="utf-8")  # he signs in while Freefall runs
        await drain(p)
        shutil.rmtree(folder)  # and the folder goes away
        await drain(p)
        await asyncio.sleep(0)
        assert [pl.config_dir for pl in FakePool.made] == [None, str(folder), None]
        assert [pl.closed for pl in FakePool.made] == [True, True, False]

    asyncio.run(go())


def test_a_folder_that_is_not_safe_ends_the_request_and_never_goes_to_the_other_account(tmp_path):
    from freefall.providers import claude_cli

    folder = _own(tmp_path)
    folder.chmod(0o750)
    p = provider(sign_in=lambda: claude_cli.config_dir(tmp_path))
    with pytest.raises(ProviderError, match="not safe"):
        asyncio.run(drain(p))
    assert not FakePool.made or not any(pl.asked for pl in FakePool.made)
