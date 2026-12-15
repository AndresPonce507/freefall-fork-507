"""The list of everything that failed: one JSON line per failure in ~/.freefall/issues.jsonl.

Local only; nothing here is ever sent anywhere. The engine watches the events Telemetry writes
and the app appends its own lines in the same format. Text he typed is never copied in, and
writing a line must never slow down, change or break a request: any error only loses the line.

A line: at, build, from, kind, app, asked, why, run, elements, t, and screen: the path of the JPEG of his
screen when it happened, in the folder next to this file (issues/, newest 40 kept), or "" when none was kept
(he was typing or giving a secret, no frame was fresh, or the folder could not be written).
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import stat
import subprocess
import threading
import time
import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any

from . import __version__
from .redact import redact
from .types import Frame

MAX_BYTES = 2 * 1024 * 1024  # past this the file becomes issues.old.jsonl; both are read
REPEAT_S = 10  # at most one line per problem in this long
SHOT_S = 10  # a screen picture is kept only if the frame is this fresh and nobody typed on this Mac in this long
KEEP, MAX_SHOT = 40, 2 * 1024 * 1024  # pictures kept; a bigger frame is not kept
PICTURE = re.compile(r"\d+\.jpg")
ASKED, WHY = 200, 300
SLOW_S = 8
NOT_FAILURES = ("Esc pressed twice", "Ctrl+C", "stopped", "command failed or denied")  # his stops; a refusal is recorded where it happens
SOFT = ("slow", "nothing_listed", "he_said_so", "asked_back")  # a note about the request, not a failed one
FAILED = re.compile(r"(?P<cmd>.*) failed \((?P<err>.*)\); the rest of that turn did not run\.", re.DOTALL)
STALE = "The screen changed before that click; it did not run."
SAID = re.compile(r"(that|it)\s+(didn['’]?t|did\s*not|doesn['’]?t)\s+work|that['’]?s\s+(wrong|not\s+right)|no\s+funcion[oó]|no\s+sirvi[oó]", re.IGNORECASE)
TYPED = re.compile(r"\b(?:type|write)\b([^\n]*)", re.IGNORECASE)  # the rest of a line from `type`: type "text", type #3 "text", type in "To" "text"
STRING = re.compile(r"""(["'])((?:(?!\1)[^\\\n]|\\.?)*)(?:\1|$)""", re.MULTILINE)  # an unclosed string runs to the line's end, so the scan never starts again
BARE = re.compile(r"[\s:]*(?:#\d+)?[\s:]*(.*)")  # type text, type #3 text
_SMART = str.maketrans("“”„‘’", "\"\"\"''")
NUMBERS = re.compile(r"\d(?:[ .-]?\d){6,}|(?:\b(?:zero|one|two|three|four|five|six|seven|eight|nine|cero|uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve)\b[ ,.-]*){4,}", re.IGNORECASE)  # a number, or digits said as words
SECRET = re.compile(r"\b(?:password|passcode|passphrase|pin|key|token|secret|cvv|cvc|ssn|card|contraseña|clave|tarjeta)\W+(?:\w+\W+){0,2}?(?:is|es)\b", re.IGNORECASE)  # he is giving one
QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*(?:”|$)|(?<!\w)'[^']*'(?!\w)")
_last: dict[tuple[str, str], float] = {}
_typed_at = -1e9  # when any session last typed, or was asked to (monotonic): the Mac has one screen, whichever session fails
_pool = ThreadPoolExecutor(1, thread_name_prefix="issue-screen")  # one writer, so the event loop never waits on a disk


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
    """What a `type` step types: each quoted string (any case, any quotes), else the bare rest of the line; also with \\" unescaped."""
    found = set()
    for line in TYPED.finditer(text.translate(_SMART)):  # the same length, so spans in it are spans in `text`
        a, rest = line.start(1), line.group(1)
        found.update(text[a + m.start(2) : a + m.end(2)] for m in STRING.finditer(rest))
        if not STRING.search(rest) and (bare := BARE.fullmatch(rest)):
            found.add(text[a + bare.start(1) : a + bare.end(1)])
    return found | {t.replace('\\"', '"') for t in found}


def scrub(text: str, *typed: str) -> str:
    """Text with what he typed taken out: the quoted text of a `type` step, any typed text seen (4+ characters), numbers in quotes."""
    text = TYPED.sub(lambda m: STRING.sub('"…"', m.group().translate(_SMART)), text)
    for t in typed:
        if len(t) >= 4 and t.lower() in text.lower():  # a long paste is not compiled into a pattern unless it is here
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
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink > 1:  # a hard link would write through to some other file
        os.close(fd)
        raise OSError(f"{path} is not a plain file")
    os.fchmod(fd, 0o600)  # a list made before this was world-readable stays no longer
    return fd


def _trim(path: Path) -> None:
    """Past MAX_BYTES the list becomes issues.old.jsonl. One writer does it; one that finds it busy just appends."""
    with contextlib.suppress(OSError):
        lock = os.open(path.parent, os.O_RDONLY)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if path.stat().st_size > MAX_BYTES:
                os.replace(path, path.with_suffix(".old.jsonl"))
        finally:
            os.close(lock)


def write(path: str | Path, entry: dict[str, Any]) -> None:
    """Append one line in one write. A torn last line is closed first; a big file becomes issues.old.jsonl."""
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _trim(path)
    fd = _open(path, os.O_CREAT | os.O_RDWR | os.O_APPEND)
    try:
        size = os.fstat(fd).st_size
        torn = size > 0 and os.pread(fd, 1, size - 1) != b"\n"
        os.write(fd, (b"\n" if torn else b"") + json.dumps(entry).encode() + b"\n")
    finally:
        os.close(fd)


def _rm(file: Path) -> None:
    with contextlib.suppress(OSError):
        file.unlink()


def _fill(fd: int, file: Path, jpeg: bytes) -> None:
    """On the writer thread: the picture's bytes (a failed write leaves no file), then only the newest KEEP stay."""
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(jpeg)
    except OSError:
        _rm(file)
    with contextlib.suppress(OSError):
        names = sorted(e.name for e in os.scandir(file.parent) if PICTURE.fullmatch(e.name) and e.is_file(follow_symlinks=False))
        for name in names[:-KEEP]:
            _rm(file.parent / name)


def _picture(path: Path, jpeg: bytes) -> str:
    """Make one owner-only picture file in the folder next to the list and hand its bytes to the writer. Its path, or "" if it cannot be made."""
    folder = path.with_suffix("")
    try:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        st = folder.lstat()  # a link planted at the folder is not followed
        if len(jpeg) > MAX_SHOT or not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid():
            return ""
        file = folder / f"{time.time_ns()}.jpg"
        _pool.submit(_fill, _open(file, os.O_CREAT | os.O_EXCL | os.O_WRONLY), file, jpeg)
        return str(file)
    except OSError:
        return ""


def screen_of(path: str | Path, row: dict[str, Any]) -> str:
    """The picture a line points at, only if it is a plain file in this list's folder: a line is data, its path is never followed."""
    name = Path(str(row.get("screen") or "")).name
    file = Path(path).with_suffix("") / name
    with contextlib.suppress(OSError):
        st = file.lstat()  # not a link, not a hard link to some other file
        if PICTURE.fullmatch(name) and stat.S_ISREG(st.st_mode) and st.st_nlink == 1:
            return str(file)
    return ""


def record(path: str | Path, kind: str, why: str, *, app: str = "", asked: str = "", run: str = "",
           elements: int | None = None, t: float | None = None, jpeg: bytes | None = None) -> None:
    """Add one problem to the list; a repeat inside REPEAT_S is dropped. Its caller (Watcher.observe) swallows every error."""
    why, asked, app = redact(why)[:WHY], redact(asked)[:ASKED], redact(app)[:ASKED]  # a key is taken out before the cut, so half of one cannot stay
    key, now = (str(path), fingerprint(kind, app, why)), time.monotonic()
    if now - _last.get(key, -REPEAT_S) < REPEAT_S:
        return
    shot = _picture(Path(path), jpeg) if jpeg else ""  # a picture that fails only leaves the line without one
    write(path, {"at": _stamp(), "build": build(), "from": "engine", "kind": kind, "app": app, "asked": asked,
                 "why": why, "run": run, "elements": elements, "t": t, "screen": shot})
    if len(_last) > 500:
        _last.clear()
    _last[key] = now  # only after the line is in, so a failed write does not hide the next try


def load(path: str | Path) -> list[dict[str, Any]]:
    """Every readable line, the old file first; a torn or foreign line is skipped."""
    rows: list[dict[str, Any]] = []
    for part in (Path(path).with_suffix(".old.jsonl"), Path(path)):
        with contextlib.suppress(OSError), os.fdopen(_open(part, os.O_RDONLY), "rb") as fh:
            for raw in fh.read().splitlines():
                with contextlib.suppress(ValueError, RecursionError):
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
    """Close a problem and delete its pictures."""
    shots = [screen_of(path, o) for p in open_problems(load(path)) if p["id"] == pid for o in p["occurrences"]]
    write(path, {"at": _stamp(), "kind": "fixed", "id": pid, "note": note[:WHY]})
    for shot in filter(None, shots):
        _rm(Path(shot))


class Watcher:
    """Reads the events one session's Telemetry writes and records the failures among them."""

    def __init__(self, path: str | Path, run: str, screen: Callable[[], Frame | None] | None = None) -> None:
        self.path, self.run, self.screen, self.lock = Path(path), run, screen, threading.Lock()  # screen: the newest frame, if any
        self.asked = self.app = ""
        self.no_shot = False  # this request involved typing: no picture of his screen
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
               run=self.run, elements=elements, t=rec.get("t"), jpeg=self._jpeg(rec))

    def _jpeg(self, rec: dict[str, Any]) -> bytes | None:
        """The newest screen frame, if it is fresh and he was not typing in this request or just before it: what he typed is on the screen."""
        now = rec.get("t")
        if self.screen is None or self.no_shot or now is None or time.monotonic() - _typed_at < SHOT_S:
            return None
        with contextlib.suppress(Exception):  # a failing frame source only loses the picture
            if (frame := self.screen()) and now - frame.t <= SHOT_S:
                return frame.jpeg
        return None

    def _hush(self) -> None:
        global _typed_at
        self.no_shot, _typed_at = True, time.monotonic()

    def _typing(self, *typed: str) -> None:
        self.typing, self.asked = True, ""  # his request held what he wanted typed, maybe written another way
        self.typed.update(typed)
        self._hush()

    def _settle(self, rec: dict[str, Any]) -> None:
        """A stale click that no later turn repaired is a problem of its own."""
        if self.stale:
            self.stale = False
            self._note("step_failed", "stale_target: " + STALE, rec)

    def _start(self, rec: dict[str, Any]) -> None:
        self._settle(rec)
        self.start, self.new, self.empty, self.hit, self.typing, self.asked = rec["t"], True, False, False, False, ""
        self.typed, self.no_shot = set(), False  # one request's typing is not another's (_typed_at still holds back the next few seconds)
        if rec.get("instant") == "type":
            self._typing()

    def _turn(self, rec: dict[str, Any]) -> None:
        ctx, elements = rec.get("context") or "", rec.get("elements")
        self.turn_t, self.stale = rec["t"], False  # the next turn repairs a stale click
        if SECRET.search(said := ctx.split("\n", 1)[0].partition(": ")[2]):
            self._typing()  # he is giving a secret: nothing of the request is kept
        elif TYPED.search(said) or NUMBERS.search(said):
            self._hush()  # asked to type, or a number: no picture, though nothing was typed yet
        self.asked = "" if self.typing else NUMBERS.sub("…", redact(said))[:ASKED]
        self.app = (re.findall(r"\nFront app: (.*)", ctx) or [""])[-1].strip()  # the last one: the request and the screen can hold one too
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
