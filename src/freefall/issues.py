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
import threading
import time
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any

from . import __version__

MAX_BYTES = 2 * 1024 * 1024  # past this the newest half stays
REPEAT_S = 10  # at most one line per problem in this long
ASKED, WHY = 200, 300
SLOW_S = 8
ASK_MS = 59_000  # a question that ran out of its 60 s (dispatch.ASK_S) before an answer
NOT_FAILURES = ("Esc pressed twice", "Ctrl+C", "stopped", "command failed or denied")  # his stops; a refusal is recorded where it happens
SOFT = ("slow", "nothing_listed", "he_said_so")  # a note about the request, not a failed one
FAILED = re.compile(r"(?P<cmd>.*) failed \((?P<err>.*)\); the rest of that turn did not run\.", re.DOTALL)
STALE = "The screen changed before that click; it did not run."
SAID = re.compile(r"(that|it)\s+(didn['’]?t|did\s*not|doesn['’]?t)\s+work|that['’]?s\s+(wrong|not\s+right)|no\s+funcion[oó]|no\s+sirvi[oó]", re.IGNORECASE)
TYPED = re.compile(r"\btype\b[^\n]*")  # the rest of a line from `type`: type "text", type #3 "text", type in "To" "text"
STRING = re.compile(r'"((?:[^"\\\n]|\\.)*)"')
QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”|(?<!\w)'[^']*'(?!\w)")
_last: dict[tuple[str, str], float] = {}


def default_path() -> Path:
    return Path.home() / ".freefall" / "issues.jsonl"


@cache
def build() -> str:
    """The git commit of the source folder, else the package version."""
    try:
        git = next(r / ".git" for r in Path(__file__).resolve().parents if (r / ".git").exists())
        if git.is_file():
            git = git.parent / git.read_text().split(":", 1)[1].strip()
        head = (git / "HEAD").read_text().strip()
        if not head.startswith("ref: "):
            return head[:8]
        ref, common = head[5:], git / (git / "commondir").read_text().strip() if (git / "commondir").exists() else git
        if (path := next((p for p in (git / ref, common / ref) if p.exists()), None)) is not None:
            return path.read_text().strip()[:8]
        packed = (common / "packed-refs").read_text().splitlines()
        return next(line[:8] for line in packed if line.endswith(" " + ref))
    except (OSError, StopIteration, IndexError, ValueError):
        return __version__


def typed_in(text: str) -> set[str]:
    """Every quoted string on a `type` step, as written and with its \\" unescaped."""
    found = {m.group(1) for line in TYPED.finditer(text) for m in STRING.finditer(line.group())}
    return found | {t.replace('\\"', '"') for t in found}


def scrub(text: str, *typed: str) -> str:
    """Text with what he typed taken out: the quoted text of a `type` step, and any typed text seen (4+ characters)."""
    text = TYPED.sub(lambda m: STRING.sub('"…"', m.group()), text)
    for t in typed:
        if len(t) >= 4:
            text = re.sub(re.escape(t), "…", text, flags=re.IGNORECASE)
    return text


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


def _compact(path: Path) -> None:
    with os.fdopen(_open(path, os.O_RDONLY), "rb") as fh:
        data = fh.read()
    tmp = path.with_name(path.name + ".tmp")
    with contextlib.suppress(FileNotFoundError):
        tmp.unlink()
    with os.fdopen(os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as fh:
        fh.write(data[data.find(b"\n", len(data) // 2) + 1 :])
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    dirfd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(dirfd)
    finally:
        os.close(dirfd)


def write(path: str | Path, entry: dict[str, Any]) -> None:
    """Append one line in one write. A torn last line is closed first; a big file keeps its newest half."""
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > MAX_BYTES:
        _compact(path)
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
    why, asked = why[:WHY], asked[:ASKED]
    key, now = (str(path), fingerprint(kind, app, why)), time.monotonic()
    if now - _last.get(key, -REPEAT_S) < REPEAT_S:
        return
    write(path, {"at": _stamp(), "build": build(), "from": "engine", "kind": kind, "app": app, "asked": asked,
                 "why": why, "run": run, "elements": elements, "t": t})
    if len(_last) > 500:
        _last.clear()
    _last[key] = now  # only after the line is in, so a failed write does not hide the next try


def load(path: str | Path) -> list[dict[str, Any]]:
    """Every readable line in file order; a torn or foreign line is skipped."""
    rows: list[dict[str, Any]] = []
    try:
        with os.fdopen(_open(Path(path), os.O_RDONLY), "rb") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return rows
    for raw in lines:
        with contextlib.suppress(ValueError):
            row = json.loads(raw)
            if isinstance(row, dict) and isinstance(row.get("kind"), str) and isinstance(row.get("at"), str):
                rows.append(row)
    return rows


def _text(row: dict[str, Any], key: str) -> str:
    value = row.get(key)
    return value if isinstance(value, str) else ""


def open_problems(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Open problems, newest first. A fixed mark closes everything before it; a later line opens it again."""
    found: dict[str, dict[str, Any]] = {}
    for row in rows:
        if row["kind"] == "fixed":
            found.pop(_text(row, "id"), None)
            continue
        pid = fingerprint(row["kind"], _text(row, "app"), _text(row, "why"))
        p = found.setdefault(
            pid, {"id": pid, "kind": row["kind"], "app": _text(row, "app"), "count": 0, "first": row["at"], "occurrences": []})
        p.update(count=p["count"] + 1, last=row["at"], why=_text(row, "why"), asked=_text(row, "asked"), run=_text(row, "run"))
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
        self.new = self.empty = self.hit = False
        self.handlers = {"task_start": self._start, "turn": self._turn, "turn_done": self._turn_done,
                         "interrupt": self._interrupt, "refusal": self._refusal, "provider_error": self._provider_error,
                         "timing": self._timing, "run_done": self._done}

    def observe(self, rec: dict[str, Any]) -> None:
        with contextlib.suppress(Exception), self.lock:
            if handler := self.handlers.get(rec.get("type")):
                handler(rec)

    def _note(self, kind: str, why: str, rec: dict[str, Any], asked: str | None = None, elements: int | None = None) -> None:
        self.hit = self.hit or kind not in SOFT
        record(self.path, kind, scrub(why, *self.typed), app=self.app, asked=scrub(self.asked if asked is None else asked, *self.typed),
               run=self.run, elements=elements, t=rec.get("t"))

    def _start(self, rec: dict[str, Any]) -> None:
        self.start, self.new, self.empty, self.hit, self.asked = rec["t"], True, False, False, ""

    def _turn(self, rec: dict[str, Any]) -> None:
        ctx = rec.get("context") or ""
        self.turn_t = rec["t"]
        self.asked = ctx.split("\n", 1)[0].partition(": ")[2][:ASKED]
        self.app = ctx.partition("\nFront app: ")[2].split("\n", 1)[0].strip()
        before, ended = self.prev
        if rec.get("turn") == 1 and before and rec["t"] - ended < 120 and SAID.search(self.asked):
            self._note("he_said_so", before, rec, asked=before)
        if rec.get("elements") == 0 and self.app and not self.empty:
            self.empty = True
            self._note("nothing_listed", f"no elements were listed in {self.app}", rec, elements=0)

    def _turn_done(self, rec: dict[str, Any]) -> None:
        self.typed |= typed_in(rec.get("text") or "")
        if self.new:  # nothing happened until the first words came
            self.new = False
            waited = self.turn_t - self.start + (rec.get("ttft_ms") or 0) / 1000
            if waited > SLOW_S:
                self._note("slow", f"nothing happened for {waited:.0f} s after he asked", rec)

    def _interrupt(self, rec: dict[str, Any]) -> None:
        reason = str(rec.get("reason"))
        if reason == STALE:
            self._note("step_failed", "stale_target: " + STALE, rec)
        elif m := FAILED.fullmatch(reason):
            self.typed |= typed_in(m["cmd"])
            if m["err"] != "stopped":  # his own stop is not a failure
                self._note("step_failed", m["err"], rec)

    def _refusal(self, rec: dict[str, Any]) -> None:
        self._note(str(rec.get("kind")), str(rec.get("reason")), rec)

    def _provider_error(self, rec: dict[str, Any]) -> None:
        self._note("request_failed", str(rec.get("error")), rec)

    def _timing(self, rec: dict[str, Any]) -> None:
        """Older records: a deny that waited out its minute was a question nobody answered."""
        if (rec.get("extra") or {}).get("verdict") == "deny" and not self.hit and (rec.get("clocks") or {}).get("dispatch", 0) >= ASK_MS:
            self._note("no_answer", "a question was waiting and nobody answered", rec)

    def _done(self, rec: dict[str, Any]) -> None:
        self.prev = (self.asked, rec["t"])
        status, why = rec.get("status"), str(rec.get("error") or rec.get("summary") or rec.get("status"))
        failed = status in ("error", "timeout", "max_turns", "unverified")
        if (failed or status == "stopped" and why not in NOT_FAILURES) and not self.hit:
            self._note("request_failed", why, rec)
