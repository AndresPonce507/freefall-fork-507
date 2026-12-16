"""The Claude Code CLI as a text-only process, on the user's own Claude plan.

`claude` is found only in trusted places and runs with no API key, no tools, plugins, hooks, skills or MCP
servers, in an empty private folder, one process per request. A process counts only when its `init` event
lists no tool, no MCP server, no skill, the plan sign-in and Anthropic's own servers; text before that, a hook,
or any tool use kills it. A request with no text after HEDGE_S (more when Claude is slow, and at most 2 times in
10 requests: `claude_plan.Pace`, a second request costs his plan too) goes to one more process, checked the same way:
the first text wins and the other is killed. Waiting processes end after REST_S unused. Stop and close are SIGKILL on the whole group.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import shutil
import signal
import stat
import subprocess
import tempfile
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import trusted_bin
from .base import Ended, ProviderError

FIRST_TEXT_S = 20.0  # no text within this long: stop
TOTAL_S = 60.0  # a whole answer takes at most this long
HEDGE_S = 1.8  # the process has had the request this long with no text: it goes to one more process
RETRY_S = 2.0  # one retry with no error status: the next one or this long ends the request
REST_S = 300.0  # not used or warmed this long: the waiting processes end
_FLAGS = ("-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
          "--include-partial-messages", "--include-hook-events", "--safe-mode", "--disable-slash-commands",
          "--strict-mcp-config", "--tools", "", "--no-session-persistence", "--permission-mode", "dontAsk")
_MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\[\]-]*$")
_OK_BLOCKS = {"text", "thinking", "redacted_thinking"}
_STOPPED = "Freefall stopped Claude because it started with a tool, a server or an API key."
_OFF = "Freefall turned Claude off."
_GONE = "Claude stopped before it answered. It may need an update, so ask for help with the Claude program."
_SIGNS = (".credentials.json", ".claude.json")  # Claude writes these when it signs in; only whether one exists is looked at
_NEWER = ("served_by_anthropic", "skills", "slash_commands")  # an init without these is from a Claude too old to trust
_STILL = " Open, scroll, go to and type still work."  # what needs no Claude
_OFFLINE = "Freefall can't reach Claude. Check the internet connection." + _STILL
_LIMIT = "Your Claude plan limit was reached. Try again later." + _STILL
_RESET = r"(?i)\bresets?\s+(?:at\s+)?(\d{1,2}(?::\d\d)?\s?[ap]m)\b"  # the time Claude gives for a plan limit, if it does
_DONE = object()
log = logging.getLogger("freefall.claude")


def find_claude(config: Any = None, env: dict[str, str] | None = None, home: Path | None = None) -> str | None:
    """Absolute path to the user's Claude CLI, or None, by the trust rules of `trusted_bin`."""
    if trusted_bin.ownership_issue():
        return None
    env = os.environ if env is None else env
    explicit = (getattr(config, "claude_bin", "") or env.get("FREEFALL_CLAUDE_BIN") or "").strip()
    if explicit:
        path = os.path.expanduser(explicit)
        return trusted_bin.trusted_executable(path) if os.path.isabs(path) else None
    folders = dict.fromkeys([*trusted_bin._candidate_dirs(home or Path.home()), *trusted_bin._path_dirs(env)])
    found = (trusted_bin.trusted_executable(os.path.join(f, "claude")) for f in folders if trusted_bin._safe_owner(Path(f)))
    return next(filter(None, found), None)


def _env(claude: str, config_dir: str | None = None) -> dict[str, str]:
    """The trimmed environment of `trusted_bin.child_env` (no keys), Freefall's own sign-in folder if given."""
    env = trusted_bin.child_env(claude)
    env.update(MAX_THINKING_TOKENS="0", CLAUDE_CODE_DISABLE_THINKING="1", CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1")  # Sonnet 5.5 still decides when to think: an easy question (prompt.py) is what keeps it from it
    if config_dir:
        env["CLAUDE_CONFIG_DIR"] = config_dir
    return env


def _alone(path: Path) -> bool:
    """A real folder (not a link) that only this user can enter."""
    try:
        st = path.lstat()
    except OSError:
        return False
    return stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o077


def _settings_ok(folder: Path) -> bool:
    """No settings file in the folder that sets an environment (a server address) or a key command."""
    for name in ("settings.json", "settings.local.json"):
        try:
            data = json.loads((folder / name).read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            return False
        if not isinstance(data, dict) or data.keys() & {"env", "apiKeyHelper"}:
            return False
    return True


def config_dir(home: Path | None = None) -> str | None:
    """~/.freefall/claude when it is there, safe and signed in to once (no check: Claude's own answer says when it is gone);
    None for no folder or an empty one (the usual sign-in); a folder that is not safe raises, never the other account."""
    folder = (home or Path.home()) / ".freefall" / "claude"
    if not os.path.lexists(folder):
        return None
    if not (_alone(folder) and not folder.parent.is_symlink() and trusted_bin._safe_owner(folder.parent) and _settings_ok(folder)):
        raise ProviderError("Freefall's Claude sign-in folder is not safe to use. Open Freefall > Settings > Models.")
    return str(folder) if any((folder / name).exists() for name in _SIGNS) else None


def login_status(claude: str, config_dir: str | None = None, timeout: float = 15) -> str:
    """"claude" (the plan), "api-key", "signed-out" or "unknown" from `claude auth status --json`.
    The output itself is never returned or printed."""
    try:
        r = subprocess.run([claude, "auth", "status", "--json"], check=False, capture_output=True, text=True,
                           timeout=timeout, stdin=subprocess.DEVNULL, env=_env(claude, config_dir), cwd=str(Path.home()))
    except (OSError, subprocess.SubprocessError):
        r = None
    try:
        info = json.loads(r.stdout) if r else None
    except ValueError:
        info = None
    if not isinstance(info, dict) or not isinstance(info.get("loggedIn"), bool):
        return "unknown"
    if not info["loggedIn"]:
        return "signed-out"
    return "claude" if info.get("authMethod") == "claude.ai" else "api-key"


# ------------------------------------------------------------------ reading events
def _d(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _violation(ev: dict, init: bool) -> bool:
    """True when this event shows a tool, a server, a key or a hook, or text before `init` proved the lockdown."""
    kind, event = ev.get("type"), _d(ev.get("event"))
    if kind == "system":
        if ev.get("subtype") == "init":
            return not (ev.get("tools") == [] and ev.get("mcp_servers") == [] and ev.get("apiKeySource") == "none"
                        and ev.get("served_by_anthropic") is True and ev.get("skills") == [] and ev.get("slash_commands") == [])
        return str(ev.get("subtype")).startswith("hook")
    if kind == "stream_event":
        started = event.get("type") == "content_block_start"
        return not init or (started and _d(event.get("content_block")).get("type") not in _OK_BLOCKS)
    if kind == "assistant":
        blocks = _d(ev.get("message")).get("content")
        return not init or any(_d(b).get("type") not in _OK_BLOCKS for b in blocks if isinstance(blocks, list))
    return kind == "result" and not init and not ev.get("is_error")


def _stop(ev: dict, init: bool) -> str | None:
    """The plain sentence to stop with when this event ends the request, else None."""
    if _violation(ev, init):
        return "Claude needs an update. Ask for help with the Claude program." if ev.get("subtype") == "init" and not set(_NEWER) <= ev.keys() else _STOPPED
    return None


def _retry(ev: dict, seen: list[tuple[float, int | None]], config_dir: str | None) -> str | None:
    """The sentence when this `api_retry` ends the request: a rate limit does; a sign-in error or no status may be a
    renewal or a blip, so the first is waited out (`seen` lists them) and the second ends it."""
    if seen and ev.get("type") == "stream_event":
        seen.clear()  # the retry healed: the answer goes on
    status = ev.get("error_status")
    if ev.get("subtype") != "api_retry" or status not in (None, 401, 429):
        return None
    seen.append((time.monotonic(), status))
    if status == 429:
        return _LIMIT
    return (_signed_out(config_dir) if status == 401 else _OFFLINE) if len(seen) > 1 else None


def _text(ev: dict) -> str:
    event = _d(ev.get("event"))
    delta = _d(event.get("delta"))
    ok = ev.get("type") == "stream_event" and event.get("type") == "content_block_delta"
    return delta["text"] if ok and delta.get("type") == "text_delta" and isinstance(delta.get("text"), str) else ""


def _signed_out(config_dir: str | None) -> str:
    return ("Freefall's Claude sign-in has run out. " if config_dir else "Claude is not signed in. ") + "Open Freefall > Settings > Models and press Sign in."


def _plain(text: str, config_dir: str | None = None) -> str:
    """One plain sentence for an error result; the CLI's own words are untrusted and never shown."""
    low = text.lower()
    if any(w in low for w in ("/login", "log in", "logged in", "authenticat", "invalid api key")):
        return _signed_out(config_dir)
    if "limit" in low or "429" in low:
        return f"Your Claude plan limit was reached. It resets at {r[1]}.{_STILL}" if (r := re.search(_RESET, text)) else _LIMIT
    return "Claude ran into a problem. Try again."


# ------------------------------------------------------------------ one process
class _Child:
    """One Claude process, killed as a group."""

    def __init__(self, proc: asyncio.subprocess.Process):
        self.proc = proc
        trusted_bin._LIVE_PIDS.add(proc.pid)

    def kill(self) -> None:
        if self.proc.returncode is None:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except OSError:
                pass
        trusted_bin._LIVE_PIDS.discard(self.proc.pid)

    async def reap(self, timeout: float = 1.0) -> None:
        try:
            await asyncio.wait_for(self.proc.wait(), timeout)
        except TimeoutError:
            pass

    async def read(self, timeout: float) -> dict | None:
        """The next event ({} for a line that is not a JSON object), None when the process is gone."""
        try:
            line = await asyncio.wait_for(self.proc.stdout.readline(), timeout)
        except (ValueError, asyncio.LimitOverrunError) as exc:
            raise ProviderError("Claude sent a line that was too long.") from exc
        if not line:
            return None
        try:
            return _d(json.loads(line))
        except ValueError:
            return {}


# ------------------------------------------------------------------ one request
class ClaudeTurn:
    """One request, never reused. Iterate for the text as it arrives. It runs on one process; with no text after
    the pace's wait from when that process has the request, it also runs on one more: the first text is the only one heard."""

    input_tokens: int | None = None
    output_tokens: int | None = None

    def __init__(self, pool: ClaudePool, spawn: asyncio.Task, text: str, images: Sequence[bytes]):
        content: list[dict] = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                            "data": base64.b64encode(jpeg).decode()}} for jpeg in images]
        content.append({"type": "text", "text": text})  # no cache_control of ours: the CLI sets its own, and Claude refuses a mix (400)
        self._line = (json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n").encode()
        self._pool, self._kids, self._tries, self._winner, self._cancelled = pool, [], [], None, False
        self._mark, self._sent = pool._pace.begin(), asyncio.Event()  # `_sent`: the first process has the request
        self._q: asyncio.Queue = asyncio.Queue()
        self._t0 = time.monotonic()
        self._task = asyncio.create_task(self._run(spawn))
        pool._turns.add(self._task)
        self._task.add_done_callback(pool._turns.discard)

    async def __aiter__(self):
        try:
            while (item := await self._q.get()) is not _DONE:
                if isinstance(item, ProviderError):
                    raise item
                if self._cancelled:
                    return
                yield item
        finally:  # whoever stops listening ends the processes
            self._cancelled = True
            self._kill()

    async def cancel(self) -> None:
        """Stop now: kill first, then report. No later text is passed on; safe to call again, early or late."""
        self._cancelled = True
        self._kill()
        while not self._q.empty():
            self._q.get_nowait()
        self._q.put_nowait(_DONE)
        await asyncio.gather(*(c.reap(0.05) for c in self._kids))

    def _kill(self, keep: _Child | None = None) -> None:
        for child in self._kids:
            if child is not keep:
                child.kill()

    def _left(self, seconds: float) -> float:
        return self._t0 + seconds - time.monotonic()

    async def _run(self, spawn: asyncio.Task) -> None:
        try:
            err = await self._settle(spawn)
        finally:
            self._kill()
            for task in self._tries:
                task.cancel()
            await asyncio.gather(*self._tries, return_exceptions=True)  # each kills its own process on the way out
        self._q.put_nowait(ProviderError(_OFF) if err and self._pool._closed else err or _DONE)
        await asyncio.gather(*(c.reap() for c in self._kids))
        self._pool._live.difference_update(self._kids)

    async def _settle(self, spawn: asyncio.Task) -> ProviderError | None:
        """None when an attempt ended well; else the first one's error, as soon as it is final or both failed."""
        first = asyncio.ensure_future(self._try(spawn))
        self._tries = [first]
        if await self._hedge(first):
            self._tries.append(asyncio.ensure_future(self._try(self._pool._take())))  # never more than one extra
        pending, errs = set(self._tries), {}
        while pending:
            done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            for task in filter(lambda t: not t.cancelled(), done):
                errs[task] = task.result()
                if errs[task] and task is not first:
                    log.warning("Claude's second process was dropped: %s", errs[task])
                if errs[task] is None or (task is first and isinstance(errs[task], Ended)):
                    return errs[task]
        return errs.get(first) or next(iter(errs.values()), None)

    async def _hedge(self, first: asyncio.Future) -> bool:
        """True when the first process has had the request for the pace's wait with no text, and the pace allows one more."""
        pace = self._pool._pace
        sent = asyncio.ensure_future(self._sent.wait())
        await asyncio.wait({first, sent}, return_when=asyncio.FIRST_COMPLETED)
        sent.cancel()
        if not first.done():
            await asyncio.wait({first}, timeout=pace.wait(self._pool._hedge_s))
        return not (first.done() or self._winner or self._cancelled or self._pool._closed) and pace.allow(self._mark)

    async def _try(self, spawn: asyncio.Task) -> ProviderError | None:
        """One process answering this request: its error, or None."""
        child = None
        try:
            child = await asyncio.wait_for(spawn, self._left(FIRST_TEXT_S))
            self._kids.append(child)
            if self._winner:  # another process already has the first text
                raise asyncio.CancelledError
            if not self._cancelled:
                child.proc.stdin.write(self._line)
                await child.proc.stdin.drain()
                self._sent.set()
                await self._read(child, time.monotonic())
        except TimeoutError:
            return ProviderError("Claude took too long to answer. Try again.")
        except (BrokenPipeError, ConnectionResetError):
            return ProviderError(_GONE)
        except ProviderError as exc:
            return exc
        finally:
            if child is None and spawn.done() and not spawn.cancelled() and spawn.exception() is None:
                self._kids.append(child := spawn.result())  # its start finished in the very turn this try was cancelled
            if child:
                child.kill()
        return None

    def _win(self, child: _Child, sent_at: float) -> None:
        """The first text: this process is the only one heard from now on, the other is killed."""
        if self._winner is None:
            self._winner = child
            self._pool._pace.times.append(time.monotonic() - sent_at)
            self._kill(keep=child)
            for task in set(self._tries) - {asyncio.current_task()}:
                task.cancel()

    async def _read(self, child: _Child, sent_at: float) -> None:
        init = got = False
        tail = ""  # the last character passed on
        seen: list[tuple[float, int | None]] = []
        while True:
            left = self._left(TOTAL_S if got else min(FIRST_TEXT_S, TOTAL_S))
            cut = seen[0][0] + RETRY_S - time.monotonic() if seen and seen[0][1] is None else left
            try:
                ev = await child.read(min(left, cut))
            except TimeoutError:
                if cut < left:  # a retry with no status, and nothing after it
                    raise Ended(_OFFLINE) from None
                raise
            if self._cancelled:
                return
            if self._winner not in (None, child):
                raise asyncio.CancelledError  # not a success: on Python 3.11 a cancel can arrive as a line
            if ev is None:
                raise ProviderError("Claude stopped in the middle of an answer." if got else _GONE)
            if stop := _stop(ev, init) or _retry(ev, seen, self._pool._config_dir):
                raise Ended(stop)
            init = init or (ev.get("type") == "system" and ev.get("subtype") == "init")
            if ev.get("type") == "result":
                return self._finish(ev)
            if tail not in ("", "\n") and _d(ev.get("event")).get("type") == "content_block_stop":
                self._q.put_nowait(tail := "\n")  # a block ended mid-line: the line is complete, don't wait for the end
            if text := _text(ev):
                self._win(child, sent_at)
                got, tail = True, text[-1]
                self._q.put_nowait(text)

    def _finish(self, ev: dict) -> None:
        if ev.get("is_error"):
            raise Ended(_plain(str(ev.get("result") or ev.get("subtype") or ""), self._pool._config_dir))
        usage = _d(ev.get("usage"))
        keys = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
        self.input_tokens = sum(v for k in keys if isinstance(v := usage.get(k), int))
        out = usage.get("output_tokens")
        self.output_tokens = out if isinstance(out, int) else None


# ------------------------------------------------------------------ the pool
class ClaudePool:
    """Standby Claude processes for one system prompt. A request takes one and a replacement starts
    behind it; with none ready a new one starts. A process serves one request and is then killed."""

    def __init__(self, claude: str, model: str, system: str, *, size: int = 2, config_dir: str | None = None,
                 hedge_s: float = HEDGE_S, rest_s: float = REST_S, pace: Any):  # pace: a claude_plan.Pace
        if not os.path.isabs(claude) or not _MODEL.match(model):
            raise ProviderError("Freefall will not run that Claude program or model name.")
        self._argv = [claude, *_FLAGS, "--model", model, "--effort", "low",
                      "--settings", '{"alwaysThinkingEnabled":false}', "--system-prompt", system]
        self._size, self._closed, self._cwd, self._config_dir = size, False, None, config_dir
        self._hedge_s, self._rest_s, self._rest, self._pace = hedge_s, rest_s, None, pace
        self._standby: list[asyncio.Task] = []
        self._spawning: set[asyncio.Task] = set()
        self._live: set[_Child] = set()
        self._turns: set[asyncio.Task] = set()

    def start(self) -> None:
        """Start the standby processes, without waiting for them. Nothing is sent to Claude."""
        self._fill()
        self._touch()

    def ask(self, text: str, images: Sequence[bytes] = ()) -> ClaudeTurn:
        """Send a request on a standby process (or a new one) at once. Every JPEG goes inline, in order, before the text."""
        if self._closed:
            raise ProviderError(_OFF)
        self._touch()
        return ClaudeTurn(self, self._take(), text, images)

    async def close(self) -> None:
        """Kill every process this pool started. Requests still running end with a plain error."""
        self._closed = True
        self._touch(False)
        await asyncio.gather(*self._spawning, return_exceptions=True)
        children = list(self._live)
        for child in children:
            child.kill()
        await asyncio.gather(*(c.reap() for c in children), *self._turns, return_exceptions=True)
        self._live.clear()
        if self._cwd:
            shutil.rmtree(self._cwd, ignore_errors=True)

    def _touch(self, arm: bool = True) -> None:
        """Used or warmed just now: one timer, replaced on every use, none while idle or closed."""
        if self._rest:
            self._rest.cancel()
        self._rest = asyncio.get_running_loop().call_later(self._rest_s, self._sleep) if arm and not self._closed else None

    def _sleep(self) -> None:
        """Unused for the rest: end the waiting processes; the next start or request makes new ones."""
        standby, self._standby, self._rest = self._standby, [], None
        for task in standby:
            task.add_done_callback(self._drop)

    def _drop(self, task: asyncio.Task) -> None:
        if not task.cancelled() and not task.exception():
            task.result().kill()
            self._live.discard(task.result())

    def _fill(self) -> None:
        while not self._closed and len(self._standby) < self._size:
            self._standby.append(self._spawn_task())

    def _spawn_task(self) -> asyncio.Task:
        task = asyncio.create_task(self._spawn())
        self._spawning.add(task)
        task.add_done_callback(self._spawning.discard)
        task.add_done_callback(lambda t: t.cancelled() or t.exception())  # a failed standby is just dropped
        return task

    def _take(self) -> asyncio.Task:
        while self._standby:
            task = self._standby.pop(0)
            if not task.done():
                break
            if not task.cancelled() and not task.exception():
                if task.result().proc.returncode is None:
                    break
                task.result().kill()  # also leaves the exit list
                self._live.discard(task.result())
        else:
            task = self._spawn_task()
        self._fill()
        return task

    async def _spawn(self) -> _Child:
        if self._closed:
            raise ProviderError(_OFF)
        self._cwd = self._cwd or tempfile.mkdtemp(prefix="freefall-claude-")
        pipe = asyncio.subprocess.PIPE
        try:
            proc = await asyncio.create_subprocess_exec(
                *self._argv, cwd=self._cwd, env=_env(self._argv[0], self._config_dir), stdin=pipe, stdout=pipe, stderr=asyncio.subprocess.DEVNULL,
                start_new_session=True, limit=4 * 1024 * 1024)
        except OSError as exc:
            raise ProviderError("Freefall could not start Claude.") from exc
        child = _Child(proc)
        self._live.add(child)
        if self._closed:
            child.kill()
            raise ProviderError(_OFF)
        return child
