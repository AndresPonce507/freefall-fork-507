"""Claude plan provider: plans through the user's own Claude sign-in.

`claude-plan:` hands each request to a locked-down `claude` process that the
pool in `claude_cli` keeps ready (no tools, no MCP servers, no hooks, no
environment keys). Claude only ever writes text, which goes through the same
LineParser, safety gate and mode as every other provider.

Freefall's own sign-in folder (~/.freefall/claude) decides, on every request: when it is there, safe and has been
signed in to once, every request runs with it (no check holds one up), so signing in needs no restart; with no
folder or an empty one the usual sign-in is used; a folder that is not safe ends the request, never the other account.
A pool belongs to one folder.

Pools are shared for the life of the brain, one per system prompt, at most four
keep one. A request is never refused: with none idle it goes one over, and the
extra pool closes as soon as it is idle.
`claude_cli` is imported only where it is used, so building the provider
needs no Claude install.
"""
from __future__ import annotations

import asyncio
import contextlib
import statistics
from collections import deque
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from typing import Any

from .base import Frame, Message, ProviderError, StreamTiming, ToolSpec

DEFAULT_MODEL = "claude-sonnet-5-5"
MAX_PROMPTS = 4
HEDGE_SLOW = 1.5  # a second try waits this many times the middle first-text time of the last 20 requests, if longer
HEDGE_MAX = 2  # at most this many second tries among the last 10 requests, over all prompts
CHARS_PER_TOKEN = 4  # the Claude command line cannot cap length, so stop reading at about max_tokens
CANCEL_WAIT_S = 0.1

SIGN_IN_HINT = "Run `claude auth login` in Terminal and sign in with your Claude plan."
NOT_FOUND = "Freefall can't find Claude. Ask for help with the Claude program."
INSTALL_HINT = ("Freefall could not find a trusted Claude CLI. Install it yourself (see claude.com/claude-code), "
                "run `claude auth login`, or set claude_bin / FREEFALL_CLAUDE_BIN to its absolute path.")


def _cli() -> Any:
    from . import claude_cli

    return claude_cli


class Pace:
    """How slow Claude is right now, shared by every pool, so a second try goes out only when it can help. In a
    slow hour a second request is no faster; it only spends his plan twice."""

    def __init__(self) -> None:
        self.times: deque[float] = deque(maxlen=20)  # from "the process has the request" to its first text
        self.recent: deque[list[bool]] = deque(maxlen=10)  # a mark per request: did it get a second try

    def begin(self) -> list[bool]:
        self.recent.append(mark := [False])
        return mark

    def wait(self, floor: float) -> float:
        return max(floor, HEDGE_SLOW * statistics.median(self.times)) if self.times else floor

    def allow(self, mark: list[bool]) -> bool:
        """True, and the request is marked, while fewer than HEDGE_MAX of the last 10 requests had a second try."""
        mark[0] = sum(m[0] for m in self.recent) < HEDGE_MAX
        return mark[0]


_PACE = Pace()


@dataclass
class _Shared:
    pool: Any
    busy: int = 0  # requests running on it


_POOLS: dict[tuple[str, str, str, str | None], _Shared] = {}  # (claude, model, system, sign-in folder); oldest use first
_TASKS: set[asyncio.Task] = set()


def _detach(coro) -> asyncio.Task:
    """Run `coro` on its own task: it finishes even if the caller is cancelled again."""
    task = asyncio.ensure_future(coro)
    _TASKS.add(task)
    task.add_done_callback(lambda t: (_TASKS.discard(t), t.cancelled() or t.exception()))
    return task


def _trim(keep: tuple[str, str, str, str | None] | None = None) -> None:
    """Close the oldest idle pools while more than MAX_PROMPTS exist (never `keep`)."""
    for key in list(_POOLS):
        if len(_POOLS) <= MAX_PROMPTS:
            break
        if key != keep and not _POOLS[key].busy:
            _detach(_POOLS.pop(key).pool.close())


async def close_all() -> None:
    """Kill every Claude process this module started (the brain is exiting)."""
    shared = list(_POOLS.values())
    _POOLS.clear()
    await asyncio.gather(*(s.pool.close() for s in shared), return_exceptions=True)


class ClaudePlanProvider:
    """Plans with the user's Claude plan through their own Claude CLI."""

    supports_images = True
    supports_audio_in = False
    coordinate_space = "pixels"

    def __init__(self, model: str = "", config: Any = None, *, find: Callable[[Any], str | None] | None = None,
                 pool_factory: Callable[..., Any] | None = None, sign_in: Callable[[], str | None] | None = None):
        self.model = DEFAULT_MODEL if model in ("", "default") else model
        self.name = f"claude-plan:{self.model}"
        self.timing = StreamTiming()
        self._config, self._find, self._factory, self._claude = config, find, pool_factory, None
        self._look = sign_in

    def _binary(self) -> str:
        self._claude = self._claude or (self._find or _cli().find_claude)(self._config)
        if not self._claude:
            raise ProviderError(NOT_FOUND)
        return self._claude

    def _sign_in(self) -> str | None:
        """Freefall's own sign-in folder, or None for this Mac's usual one, looked at now: a few file checks, no process."""
        return (self._look or _cli().config_dir)()

    def _shared(self, system: str, folder: str | None) -> _Shared:
        base = (self._binary(), self.model, system)
        key = (*base, folder)
        shared = _POOLS.pop(key, None)
        if shared is None:
            for old in [k for k, v in _POOLS.items() if k[:3] == base and not v.busy]:  # the other sign-in's pool
                _detach(_POOLS.pop(old).pool.close())
            pool = (self._factory or _cli().ClaudePool)(*base, config_dir=folder, pace=_PACE)
            pool.start()
            shared = _Shared(pool)
        _POOLS[key] = shared  # last in line = newest use
        _trim(keep=key)  # none idle: stay over for now, the finish of any request trims
        return shared

    def warm(self, system: str) -> None:
        """Start standby processes for this prompt, once the sign-in is known; nothing is sent to Claude."""
        with contextlib.suppress(ProviderError):  # nothing to warm without Claude or with an unsafe folder: the request says so
            self._shared(system, self._sign_in()).pool.start()  # again, so a pool at rest wakes

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        self.timing = timing = StreamTiming()
        system = "\n\n".join(m.content for m in messages if m.role == "system" and m.content)
        convo = [m for m in messages if m.role != "system" and m.content]
        text = convo[0].content if len(convo) == 1 else "\n\n".join(f"[{m.role}]\n{m.content}" for m in convo)
        shared = self._shared(system, self._sign_in())
        shared.busy += 1
        turn = None
        finished = False
        try:
            turn = shared.pool.ask(text, [f.jpeg for f in images])  # the whole screen first, then any zoom
            timing.mark_headers()
            sent, limit = 0, max_tokens * CHARS_PER_TOKEN
            async for chunk in turn:
                if not chunk:
                    continue
                if sent >= limit:  # past the length: only finish the line being written, never cut one off
                    chunk = chunk[: chunk.find("\n") + 1] or chunk
                timing.mark_token()
                sent += len(chunk)
                yield chunk
                if sent >= limit and chunk.endswith("\n"):
                    break
            else:
                finished = True
        finally:
            shared.busy -= 1
            _trim()
            timing.mark_done()
            if turn is not None:
                timing.input_tokens, timing.output_tokens = turn.input_tokens, turn.output_tokens
                if not finished:  # closed, cancelled, cut short or failed: no process keeps working
                    await asyncio.wait({_detach(turn.cancel())}, timeout=CANCEL_WAIT_S)


def create(model: str, config: Any) -> ClaudePlanProvider:
    return ClaudePlanProvider(model, config)
