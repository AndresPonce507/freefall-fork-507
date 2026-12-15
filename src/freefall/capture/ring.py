"""Thread-safe ring buffer of timestamped frames with async waiting."""
from __future__ import annotations

import asyncio
import threading
from collections import deque

from ..types import Frame


class FrameRing:
    def __init__(self, size: int = 8):
        self._frames: deque[Frame] = deque(maxlen=size)
        self._lock = threading.Lock()
        self._seq = 0
        self._waiters: list[tuple[asyncio.AbstractEventLoop, asyncio.Event]] = []
        self.last_changed_t: float | None = None

    def push(self, frame: Frame, *, seq: int | None = None) -> Frame:
        with self._lock:
            self._seq = self._seq + 1 if seq is None else seq
            frame.seq = self._seq
            self._frames.append(frame)
            if frame.changed:
                self.last_changed_t = frame.t
            waiters = list(self._waiters)
        for loop, wake in waiters:
            # Pushes come from the capture thread or the event loop; never block either.
            try:
                loop.call_soon_threadsafe(wake.set)
            except RuntimeError:  # the waiter's loop was closed under it
                pass
        return frame

    def latest(self, n: int = 1) -> list[Frame]:
        with self._lock:
            return list(self._frames)[-n:] if n > 0 else []

    def newest(self) -> Frame | None:
        with self._lock:
            return self._frames[-1] if self._frames else None

    @property
    def seq(self) -> int:
        return self._seq

    def changed_after(self, t: float) -> Frame | None:
        """First kept frame marked changed with capture time > t."""
        with self._lock:
            for f in self._frames:
                if f.changed and f.t > t:
                    return f
        return None

    async def wait_for(self, predicate, timeout: float) -> Frame | None:
        """First kept frame that satisfies `predicate`, woken by each push; None at the deadline."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        wake = asyncio.Event()
        entry = (loop, wake)
        # Registered before the first look, so no push slips between the look and the wait.
        with self._lock:
            self._waiters.append(entry)
        try:
            while True:
                wake.clear()
                with self._lock:
                    for f in self._frames:
                        if predicate(f):
                            return f
                remaining = deadline - loop.time()
                if remaining <= 0:
                    return None
                try:
                    await asyncio.wait_for(wake.wait(), remaining)
                except TimeoutError:
                    pass
        finally:
            with self._lock:
                self._waiters.remove(entry)

    async def wait_first(self, timeout: float = 5.0) -> Frame | None:
        return await self.wait_for(lambda f: True, timeout)

    async def wait_change_after(self, t: float, timeout: float) -> Frame | None:
        return await self.wait_for(lambda f: f.changed and f.t > t, timeout)
