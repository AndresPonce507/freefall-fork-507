"""The list of everything that failed: one JSON line per failure in ~/.freefall/issues.jsonl.

Local only; nothing here is ever sent anywhere. The engine watches the events Telemetry writes
and the app appends its own lines in the same format. Text he typed is never copied in, and
writing a line must never slow down, change or break a request: any error only loses the line.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import stat
import subprocess
import threading
import time
import traceback
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any

from . import __version__
from .redact import redact

MAX_BYTES = 2 * 1024 * 1024  # past this the file becomes issues.old.jsonl; both are read
REPEAT_S = 10  # at most one line per problem in this long
ASKED, WHY = 200, 300
SLOW_S = 8
NOT_FAILURES = ("Esc pressed twice", "Ctrl+C", "stopped", "command failed or denied")  # his stops; a refusal is recorded where it happens
SOFT = ("slow", "nothing_listed", "he_said_so", "asked_back")  # a note about the request, not a failed one
FAILED = re.compile(r"(?P<cmd>.*) failed \((?P<err>.*)\); the rest of that turn did not run\.", re.DOTALL)
STALE = "The screen changed before that click; it did not run."
SAID = re.compile(r"(that|it)\s+(didn['’]?t|did\s*not|doesn['’]?t)\s+work|that['’]?s\s+(wrong|not\s+right)|no\s+funcion[oó]|no\s+sirvi[oó]", re.IGNORECASE)
TYPED = re.compile(r"\b(?:type|write)\b[^\n]*")  # the rest of a line from `type`: type "text", type #3 "text", type in "To" "text"
STRING = re.compile(r'"((?:[^"\\\n]|\\.)*)"')
NUMBERS = re.compile(r"\d(?:[ .-]?\d){6,}|(?:\b(?:zero|one|two|three|four|five|six|seven|eight|nine|cero|uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve)\b[ ,.-]*){4,}", re.IGNORECASE)  # a number, or digits said as words
SECRET = re.compile(r"\b(?:password|passcode|passphrase|pin|key|token|secret|cvv|cvc|ssn|card|contraseña|clave|tarjeta)\W+(?:\w+\W+){0,2}?(?:is|es)\b", re.IGNORECASE)  # he is giving one
QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”|(?<!\w)'[^']*'(?!\w)")
_last: dict[tuple[str, str], float] = {}


def default_path() -> Path:
    return Path.home() / ".freefall" / "issues.jsonl"


@cache
def build() -> str:
    """The git commit of the source folder, else the package version."""
    git = ["git", "-C", str(Path(__file__).parent), "rev-parse", "--short=8", "HEAD"]
    try:
        return subprocess.run(git, capture_output=True, text=True, timeout=1, check=True).stdout.strip() or __version__
    except (OSError, subprocess.SubprocessError):
        return __version__


def crash(exc: BaseException) -> dict[str, str]:
    """A task that ended on an exception: its type and the line it came from, then its message."""
    where = traceback.extract_tb(exc.__traceback__)[-1:]
    at = f" at {Path(where[0].filename).name}:{where[0].lineno}" if where else ""
    return {"error": type(exc).__name__ + at, "message": str(exc)[:WHY] or ("ran past its time limit" if isinstance(exc, TimeoutError) else "")}


def typed_in(text: str) -> set[str]:
    """Every quoted string on a `type` step, as written and with its \\" unescaped."""
    found = {m.group(1) for line in TYPED.finditer(text) for m in STRING.finditer(line.group())}
    return found | {t.replace('\\"', '"') for t in found}


def scrub(text: str, *typed: str) -> str:
    """Text with what he typed taken out: the quoted text of a `type` step, any typed text seen (4+ characters), numbers in quotes."""
    text = TYPED.sub(lambda m: STRING.sub('"…"', m.group()), text)
    for t in typed:
        if len(t) >= 4:
            text = re.sub(re.escape(t), "…", text, flags=re.IGNORECASE)
    return QUOTED.sub(lambda m: NUMBERS.sub("…", m.group()), text)  # a name on the screen can be a number too


def fingerprint(kind: str, app: str, why: str) -> str:
    """The id of a problem: same kind, app and reason, with numbers and quoted text taken out."""
    plain = re.sub(r"\d+(?:\.\d+)?", "#", QUOTED.sub("", why))
    return hashlib.sha1(f"{kind}|{app}|{' '.join(plain.lower().split())}".encode()).hexdigest()[:8]


def _stamp() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _open(path: Path, flags: int) -> int:
    """Open the list itself: never through a symlink, never a pipe or device that could hang the reader."""
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise OSError(f"{path} is not a plain file")
    return fd


def write(path: str | Path, entry: dict[str, Any]) -> None:
    """Append one line in one write. A torn last line is closed first; a big file becomes issues.old.jsonl."""
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > MAX_BYTES:
        os.replace(path, path.with_suffix(".old.jsonl"))
    fd = _open(path, os.O_CREAT | os.O_RDWR | os.O_APPEND)
    try:
        size = os.fstat(fd).st_size
        torn = size > 0 and os.pread(fd, 1, size - 1) != b"\n"
        os.write(fd, (b"\n" if torn else b"") + json.dumps(entry).encode() + b"\n")
    finally:
        os.close(fd)


def record(path: str | Path, kind: str, why: str, *, app: str = "", asked: str = "", run: str = "",
           elements: int | None = None, t: float | None = None) -> None:
    """Add one problem to the list; a repeat inside REPEAT_S is dropped. Its caller (Watcher.observe) swallows every error."""
    why, asked = redact(why)[:WHY], redact(asked)[:ASKED]  # a key is taken out before the cut, so half of one cannot stay
    key, now = (str(path), fingerprint(kind, app, why)), time.monotonic()
    if now - _last.get(key, -REPEAT_S) < REPEAT_S:
        return
    write(path, {"at": _stamp(), "build": build(), "from": "engine", "kind": kind, "app": app, "asked": asked,
                 "why": why, "run": run, "elements": elements, "t": t})
    if len(_last) > 500:
        _last.clear()
    _last[key] = now  # only after the line is in, so a failed write does not hide the next try


def load(path: str | Path) -> list[dict[str, Any]]:
    """Every readable line, the old file first; a torn or foreign line is skipped."""
    rows: list[dict[str, Any]] = []
    for part in (Path(path).with_suffix(".old.jsonl"), Path(path)):
        with contextlib.suppress(OSError), os.fdopen(_open(part, os.O_RDONLY), "rb") as fh:
            for raw in fh.read().splitlines():
                with contextlib.suppress(ValueError):
                    row = json.loads(raw)
                    if isinstance(row, dict) and isinstance(row.get("kind"), str) and isinstance(row.get("at"), str):
                        rows.append(row)
    return rows


def open_problems(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Open problems, newest first. A fixed mark closes everything before it; a later line opens it again."""
    found: dict[str, dict[str, Any]] = {}
    for row in rows:
        r = {k: redact(str(row.get(k) or "")) for k in ("id", "app", "why", "asked", "run")}  # the app's lines too; any type
        if row["kind"] == "fixed":
            found.pop(r["id"], None)
            continue
        pid = fingerprint(row["kind"], r["app"], r["why"])
        p = found.setdefault(pid, {"id": pid, "kind": row["kind"], "app": r["app"], "count": 0, "first": row["at"], "occurrences": []})
        p.update(count=p["count"] + 1, last=row["at"], why=r["why"], asked=r["asked"], run=r["run"])
        p["occurrences"].append(row)
    return sorted(found.values(), key=lambda p: p["last"], reverse=True)


def mark_fixed(path: str | Path, pid: str, note: str) -> None:
    write(path, {"at": _stamp(), "kind": "fixed", "id": pid, "note": note[:WHY]})


class Watcher:
    """Reads the events one session's Telemetry writes and records the failures among them."""

    def __init__(self, path: str | Path, run: str) -> None:
        self.path, self.run, self.lock = Path(path), run, threading.Lock()
        self.asked = self.app = ""
        self.prev: tuple[str, float] = ("", -1e9)  # the last request, and when it ended
        self.typed: set[str] = set()
        self.start = self.turn_t = 0.0
        self.new = self.empty = self.hit = self.typing = self.stale = False
        self.handlers = {"task_start": self._start, "turn": self._turn, "turn_done": self._turn_done, "interrupt": self._interrupt,
                         "refusal": self._refusal, "provider_error": self._provider_error, "task_failed": self._task_failed,
                         "run_done": self._done}

    def observe(self, rec: dict[str, Any]) -> None:
        with contextlib.suppress(Exception), self.lock:
            if handler := self.handlers.get(rec.get("type")):
                handler(rec)

    def _note(self, kind: str, why: str, rec: dict[str, Any], asked: str | None = None, elements: int | None = None) -> None:
        self.hit = self.hit or kind not in SOFT
        record(self.path, kind, scrub(why, *self.typed), app=self.app, asked=scrub(self.asked if asked is None else asked, *self.typed),
               run=self.run, elements=elements, t=rec.get("t"))

    def _typing(self, *typed: str) -> None:
        self.typing, self.asked = True, ""  # his request held what he wanted typed, maybe written another way
        self.typed.update(typed)

    def _settle(self, rec: dict[str, Any]) -> None:
        """A stale click that no later turn repaired is a problem of its own."""
        if self.stale:
            self.stale = False
            self._note("step_failed", "stale_target: " + STALE, rec)

    def _start(self, rec: dict[str, Any]) -> None:
        self._settle(rec)
        self.start, self.new, self.empty, self.hit, self.typing, self.asked = rec["t"], True, False, False, False, ""
        if rec.get("instant") == "type":
            self._typing()

    def _turn(self, rec: dict[str, Any]) -> None:
        ctx, elements = rec.get("context") or "", rec.get("elements")
        self.turn_t, self.stale = rec["t"], False  # the next turn repairs a stale click
        if SECRET.search(said := ctx.split("\n", 1)[0].partition(": ")[2]):
            self._typing()  # he is giving a secret: nothing of the request is kept
        self.asked = "" if self.typing else NUMBERS.sub("…", redact(said))[:ASKED]
        self.app = ctx.partition("\nFront app: ")[2].split("\n", 1)[0].strip()
        before, ended = self.prev
        if rec.get("turn") == 1 and before and rec["t"] - ended < 120 and SAID.search(self.asked):
            self._note("he_said_so", before, rec, asked=before)
        if not elements and self.app and not self.empty:  # None: no list arrived; 0: an empty one
            self.empty = True
            self._note("nothing_listed", ("no element list arrived for " if elements is None else "no elements were listed in ") + self.app,
                       rec, elements=elements)

    def _turn_done(self, rec: dict[str, Any]) -> None:
        if typed := typed_in(rec.get("text") or ""):
            self._typing(*typed)
        if self.new:  # nothing happened until the first words came
            self.new = False
            waited = self.turn_t - self.start + (rec.get("ttft_ms") or 0) / 1000
            if waited > SLOW_S:
                self._note("slow", f"nothing happened for {waited:.0f} s after he asked", rec)

    def _interrupt(self, rec: dict[str, Any]) -> None:
        reason = str(rec.get("reason"))
        if reason == STALE:
            self.stale = True
        elif m := FAILED.fullmatch(reason):
            if typed := typed_in(m["cmd"]):
                self._typing(*typed)
            if m["err"] != "stopped":  # his own stop is not a failure
                self._note("step_failed", m["err"], rec)

    def _refusal(self, rec: dict[str, Any]) -> None:
        if rec.get("typing"):
            self._typing()
        self._note(str(rec.get("kind")), str(rec.get("reason")), rec)

    def _provider_error(self, rec: dict[str, Any]) -> None:
        self._note("request_failed", str(rec.get("error")), rec)

    def _task_failed(self, rec: dict[str, Any]) -> None:
        """The task ended on an exception; a typing task keeps only its type and line, its message may quote him."""
        if not self.hit:  # a provider error was already listed in its turn
            said = "" if self.typing else rec.get("message")
            self._note("request_failed", f"{rec.get('error')}{': ' + said if said else ''}", rec)

    def _done(self, rec: dict[str, Any]) -> None:
        self.prev = (self.asked, rec["t"])
        status, why = rec.get("status"), str(rec.get("error") or rec.get("summary") or rec.get("status"))
        failed = status in ("error", "timeout", "max_turns", "unverified")
        if (failed or status == "stopped" and why not in NOT_FAILURES) and not self.hit:
            self._note("request_failed", why, rec)
        elif status == "asked" and not self.hit:  # it ended asking him back: often words cut off or misheard
            self._note("asked_back", why, rec)
        self._settle(rec)
