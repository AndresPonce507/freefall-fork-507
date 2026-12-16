"""Local-only JSONL log of timings and events. Nothing ever leaves the machine.

One file per session under `runs/`. Each line is a JSON object with `t`
(session seconds), `type` and fields. Frames are not stored, only their
sizes and timestamps (the problem list keeps a picture of the screen when
something fails: issues.py). Every event is cleaned where it is written (records.py): no keys,
no typed words, no secrets. Treat runs/ as private all the same.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from . import records
from .clock import SessionClock
from .issues import Watcher, default_path
from .types import Frame


class Telemetry:
    def __init__(self, runs_dir: str | Path, clock: SessionClock, session_id: str | None = None, enabled: bool = True,
                 issues: str | Path | None = None, screen: Callable[[], Frame | None] | None = None):
        self.clock = clock
        self.session_id = session_id or time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        self.enabled = enabled
        self.path: Path | None = None
        self._fh = None
        self._watch: Watcher | None = None
        self._clean = records.Cleaner()
        if enabled:
            d = Path(runs_dir)
            try:  # a full disk at the start means no log, not no session
                # Typed text lands here: a new runs dir and every log are owner-only.
                # An existing dir keeps the mode its owner gave it.
                d.mkdir(mode=0o700, parents=True, exist_ok=True)
                self.path = d / f"{self.session_id}.jsonl"
                fd = os.open(self.path, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o600)
            except OSError:
                return
            self._fh = os.fdopen(fd, "a", encoding="utf-8")
            with contextlib.suppress(OSError):
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)  # says "in use" to the cleaning of old records (records.py)
            records.start(d)
            self._watch = Watcher(issues or default_path(), str(self.path), screen)  # the list of what failed (issues.py)

    def event(self, type_: str, **fields: Any) -> None:
        if not self._fh:
            return
        rec = {"t": round(self.clock.now(), 4), "type": type_, **fields}
        self._watch.observe(rec)  # never raises; it reads the event as it is, the file gets it cleaned
        try:
            kept = self._clean.event(rec)
        except Exception:  # noqa: BLE001  a cleaning that fails keeps no words at all
            kept = records.blank(rec)
        try:
            self._fh.write(json.dumps(kept, default=str) + "\n")
            self._fh.flush()
        except OSError:  # a full disk loses log lines, never the task
            self.close()
        except (TypeError, ValueError):
            pass

    def frame(self, f: Frame) -> None:
        """A frame whose changed boxes just arrived: only how much changed is kept (truth.py)."""
        if self._watch:
            self._watch.frame(f)

    def front(self, app: str) -> None:
        """The app the client says is in front now: no picture of a password manager (issues.py)."""
        if self._watch:
            self._watch.front(app)

    def close(self) -> None:
        if self._fh:
            with contextlib.suppress(OSError):  # closing writes what is left: on a full disk that fails too
                self._fh.close()
            self._fh = None


class RunRecordError(ValueError):
    def __init__(self, line: int, message: str, *, unterminated: bool = False) -> None:
        super().__init__(f"line {line}: {message}")
        self.unterminated = unterminated


def iter_run(path: str | Path) -> Iterator[dict[str, Any]]:
    """Read events in order, identifying a possibly interrupted final write."""
    with Path(path).open("rb") as fh:
        for lineno, row in enumerate(fh, 1):
            if not row.strip():
                continue
            unterminated = not row.endswith(b"\n")
            # Decode each record separately so a partial UTF-8 sequence at EOF
            # does not prevent earlier records from being read.
            try:
                line = row.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise RunRecordError(
                    lineno, "invalid UTF-8",
                    unterminated=unterminated and exc.reason == "unexpected end of data",
                ) from None
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                raise RunRecordError(lineno, "invalid JSON record", unterminated=unterminated) from None
            if not isinstance(record, dict) or not isinstance(record.get("type"), str):
                raise RunRecordError(lineno, "expected an event object with a string type")
            yield record


def read_run(path: str | Path) -> list[dict[str, Any]]:
    return list(iter_run(path))
