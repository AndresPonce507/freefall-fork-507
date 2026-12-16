"""Start the planner on the words heard so far, before he finishes the sentence.

The request goes out on a partial text and its answer is held. The settled
text takes over the request when the words are the same (`take`). Meanwhile
steps both newest answers begin with are released if `safe` allows them
(`agreed`), as live speech recognisers keep what two guesses in a row agree on.
Nothing here runs a command. `FirstAnswer` and `PinnedTable` let `Brain` use a
taken answer unchanged: its first model call streams it, and its first element
wait gets the table it was written for.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from os.path import commonprefix
from typing import Any, Protocol

from ..commands import closed_name
from ..elements import ElementStore, ElementTable
from ..providers.base import Ended, Provider
from ..types import Frame, Message, ToolSpec

# Its own list: a trailing "ok", "so" or "hey" can be the message.
_TRAILING = re.compile(r"(?:(?:^|\s+)(?:please|um|okay|now))+$")
_OPEN_END = re.compile(r"\b(?:to|the|a|an|my|of|how|me|where|and|in|on|at|for|with|say|saying|tell|ask|that|called|named|about|y|que|de|en|con|para)$", re.IGNORECASE)
log = logging.getLogger("freefall.early")


class Diverged(Exception):
    """The lines already run are not what the final answer begins with."""


class Turn(Protocol):
    def __aiter__(self) -> AsyncIterator[str]: ...
    async def cancel(self) -> None: ...


@dataclass
class Started:
    text: str  # the words it was asked with
    frame: Frame
    table: ElementTable | None
    turn: Turn


def open_ended(text: str) -> bool:
    """The words stop on one that needs another ("send an email to"): they are not the end of his sentence."""
    return _OPEN_END.search(text.strip(" .,!?")) is not None


def words(text: str) -> tuple[str, ...]:
    """The words that count: no case, no punctuation, no trailing fillers."""
    return tuple(_TRAILING.sub("", " ".join(re.findall(r"\w+", text.lower()))).split())


class _Held:
    """One asked request. A task copies what the turn writes into `text`."""

    def __init__(self, started: Started):
        self.started, self.text, self.done, self.cancelled = started, "", False, False
        self.error: Exception | None = None
        self.table_id = started.table.table if started.table else None
        self.moved = asyncio.Event()
        self.reader = asyncio.create_task(self._read())

    async def _read(self) -> None:
        try:
            async for chunk in self.started.turn:
                self.text += chunk
                self.moved.set()
        except Exception as exc:  # noqa: BLE001  a failed answer is treated as never asked
            self.error = exc
        finally:
            self.done = True
            self.moved.set()

    def complete(self) -> list[tuple[str, int]]:
        """Finished lines (stripped, no blanks) with the text offset after each; a named line is finished at its closing quote."""
        out, pos = [], 0
        for raw in self.text.splitlines(keepends=True):
            pos += len(raw)
            if not (raw.endswith(("\n", "\r")) or self.done or closed_name(raw)):
                break  # still being written
            if raw.strip():
                out.append((raw.strip(), pos))
        return out

    async def cancel(self) -> None:
        """Once, and not for an answer that finished cleanly."""
        if self.cancelled or (self.done and self.error is None):
            return
        self.cancelled = True
        self.reader.cancel()
        with contextlib.suppress(Exception):
            await self.started.turn.cancel()


class _Failed:
    """A turn that only raises the error that ended the request."""

    def __init__(self, error: Ended):
        self.error = error

    async def __aiter__(self) -> AsyncIterator[str]:
        raise self.error
        yield ""

    async def cancel(self) -> None:
        pass


class _Replay:
    """A held answer as a turn: what follows the lines that already ran, as it comes."""

    def __init__(self, held: _Held, ran: tuple[str, ...]):
        self.held, self.ran, self.cancel = held, ran, held.cancel

    async def __aiter__(self) -> AsyncIterator[str]:
        held, n = self.held, len(self.ran)
        while True:  # wait until it has written the lines that ran
            held.moved.clear()
            lines = held.complete()
            if len(lines) >= n or held.done:
                break
            await held.moved.wait()
        if tuple(line for line, _ in lines[:n]) != self.ran:
            raise Diverged
        pos = lines[n - 1][1] if n else 0
        while True:
            held.moved.clear()
            if len(held.text) > pos:
                chunk, pos = held.text[pos:], len(held.text)
                yield chunk
            elif held.done:
                break
            else:
                await held.moved.wait()
        if held.error is not None:
            raise held.error


class EarlyStart:
    def __init__(
        self,
        ask: Callable[[str], Started],
        *,
        safe: Callable[[str], bool],
        min_words: int = 3,
        fresh_s: float = 0.4,
        quiet_s: float = 0.0,
        settle_s: float = 0.55,
        max_live: int = 3,
    ):
        self._ask, self._safe, self.min_words, self.max_live = ask, safe, min_words, max_live
        self.fresh_s, self.quiet_s, self.settle_s = fresh_s, quiet_s, settle_s
        self._bg: set[asyncio.Task] = set()
        self._held: dict[tuple[str, ...], _Held] = {}  # in the order asked
        self._handed: _Held | None = None  # the one `take` gave away
        self._timer: asyncio.TimerHandle | None = None  # asks the newest text once no newer words came
        self._end()

    @property
    def table(self) -> ElementTable | None:
        """The table the lines `agreed` last gave were written for."""
        return self._table

    @property
    def ran(self) -> tuple[str, ...]:
        """The lines `agreed` released in the utterance `take` last closed."""
        return self._ran

    def _end(self) -> list[_Held]:
        if self._timer:
            self._timer.cancel()
        gone = [*self._held.values(), *([self._handed] if self._handed else [])]
        self._held, self._handed, self._timer = {}, None, None
        self._last: float | None = None
        self._made = self._off = 0  # asks sent and asks cancelled since the last `take`
        self._released: list[str] = []
        self._table: ElementTable | None = None
        self._ran: tuple[str, ...] = ()
        self._blocked = False
        self._ended: Started | None = None  # a held answer that ended the request: nothing more is asked
        return gone

    def _cancel(self, held: _Held) -> None:
        task = asyncio.get_running_loop().create_task(held.cancel())
        self._bg.add(task)
        task.add_done_callback(self._bg.discard)

    def _purge(self) -> None:
        for key in [k for k, h in self._held.items() if h.error is not None]:
            held = self._held.pop(key)
            if isinstance(held.error, Ended):  # a limit or sign-out is his whole request's answer
                s = held.started
                self._ended = Started(s.text, s.frame, None, _Failed(held.error))
            self._off += 1
            self._cancel(held)  # failed while held: as if never asked

    def hear(self, text: str) -> None:
        """Ask a partial at once when the last request is older than `fresh_s`; else once `quiet_s` passes with no newer words.
        Words that end open wait `settle_s` unchanged: a normal sentence is not over there."""
        self._purge()
        if self._timer:
            self._timer.cancel()  # newer words replace the ones that were waiting
            self._timer = None
        key, loop = words(text), asyncio.get_running_loop()
        if len(key) < self.min_words or key in self._held:
            return
        wait = self.settle_s if open_ended(text) else self.quiet_s if self._last is not None and loop.time() - self._last <= self.fresh_s else None
        if wait is None:
            self._send(text, key)
        else:
            self._timer = loop.call_later(wait, self._send, text, key)

    def _send(self, text: str, key: tuple[str, ...]) -> None:
        self._timer = None
        loop = asyncio.get_running_loop()
        if key in self._held or self._ended:
            return
        try:
            started = self._ask(text)
        except Exception:  # noqa: BLE001  never asked
            return
        self._last = loop.time()
        self._held[key] = _Held(started)
        self._made += 1
        while len(self._held) > self.max_live:
            self._off += 1
            self._cancel(self._held.pop(next(iter(self._held))))

    def agreed(self) -> list[str]:
        """New complete lines both newest answers begin with; the first one `safe` refuses ends it."""
        self._purge()
        if self._blocked or len(self._held) < 2:
            return []
        older, newer = list(self._held.values())[-2:]
        if older.table_id != newer.table_id:
            return []  # `#3` may be another element in the other answer's table
        shared = commonprefix([[line for line, _ in h.complete()] for h in (older, newer)])
        done = len(self._released)
        if shared[:done] != self._released[: len(shared)]:
            self._blocked = True  # they agree on something other than what ran
            return []
        out: list[str] = []
        for line in shared[done:]:
            if not self._safe(line):
                self._blocked = True
                break
            out.append(line)
        self._released += out
        self._table = newer.started.table
        return out

    def take(self, text: str) -> Started | None:
        """The answer asked with these words, once it has written the lines `agreed` gave; the rest are cancelled."""
        self._purge()
        held = self._held.pop(words(text), None)
        ran, ended, made, off = tuple(self._released), self._ended, self._made, self._off
        gone = self._end()
        self._ran = ran
        for other in gone:
            self._cancel(other)
        off += len(gone)
        lines = tuple(line for line, _ in held.complete()) if held else ()
        diverged = held is not None and lines[: len(ran)] != ran[: len(lines)]
        if made:  # counts only: which asks were wasted, never his words
            outcome = "ended" if ended else "none" if held is None else "diverged" if diverged else "taken"
            log.info("early asks=%d cancelled=%d outcome=%s ran=%d", made, off + diverged, outcome, len(ran))
        if ended is not None:
            return ended
        if held is None:
            return None
        if diverged:
            self._cancel(held)  # it cannot continue from what already ran
            return None
        self._handed = held
        s = held.started
        return Started(s.text, s.frame, s.table, _Replay(held, ran))

    async def drop(self) -> None:
        for held in self._end():
            self._cancel(held)
        await asyncio.gather(*self._bg)


class FirstAnswer:
    """A provider whose first `stream()` is the answer already on its way."""

    def __init__(self, started: Started, real: Provider):
        self._started: Started | None = started
        self._real, self._real_used = real, False

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)

    @property
    def timing(self) -> Any:  # the held answer has none; never show the real one's old marks
        return getattr(self._real, "timing", None) if self._real_used else None

    async def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        started, self._started = self._started, None
        if started is not None:
            sent = finished = False
            try:
                async for chunk in started.turn:
                    sent = True
                    yield chunk
                finished = True
                return
            except Exception as exc:  # broke or diverged before anything went out: ask the real one
                if sent or isinstance(exc, Ended):
                    raise
            finally:
                if not finished:
                    await started.turn.cancel()
        self._real_used = True
        async for chunk in self._real.stream(messages, images=images, tools=tools, max_tokens=max_tokens):
            yield chunk


class PinnedTable:
    """An element store whose first `wait_for` is the table the held answer
    was written for (none when it had none, or the frame is another size)."""

    def __init__(self, table: ElementTable | None, real: ElementStore):
        self._table, self._real, self._first = table, real, True

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)

    async def wait_for(self, seq: int, width: int, height: int, timeout: float = 0.3) -> ElementTable | None:
        if not self._first:
            return await self._real.wait_for(seq, width, height, timeout)
        self._first = False
        return self._table if self._table is not None and self._table.fits(width, height) else None
