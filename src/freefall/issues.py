"""The list of everything that failed: one JSON line per failure in ~/.freefall/issues.jsonl.

Local only; nothing here is ever sent anywhere. The engine watches the events Telemetry writes
and the app appends its own lines in the same format. Every row is cleaned where it is written and where it is read (issues_clean.py): text he typed,
secrets and his dictated words are never kept. Writing a line must never slow down, change or break a request: any error only loses the line.

A line: at, build, from, kind, app, asked, why, run, elements, t, and screen: the path of the JPEG of his
screen when it happened, in the folder next to this file (issues/, newest 40 kept), or "" when none was kept
(he was typing or giving a secret, no frame was fresh, or the folder could not be written).
A request called done that did nothing (truth.py) also has before (the picture at its start, same rules), sent (each
step: its line, the mode it was sent in, whether the screen answered) and took (seconds).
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
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from typing import Any

from . import __version__
from .issues_clean import (
    DICTATED,
    GAVE,
    NUMBERS,
    QUOTED,
    clean_row,
    request_kind,
    scrub,
    secret_words,
    typed_in,
)
from .overheard import said_not_for_me
from .redact import redact
from .safety.vaults import password_app
from .truth import HIS_STOPS, TOOK_OVER, Truth
from .types import Frame

MAX_BYTES = 2 * 1024 * 1024  # past this the file becomes issues.old.jsonl; both are read
REPEAT_S = 10  # at most one line per problem in this long
SHOT_S = 10  # a screen picture is kept only if the frame is this fresh and nobody typed on this Mac in this long
KEEP, MAX_SHOT, WEEK_NS = 40, 2 * 1024 * 1024, 7 * 86400 * 10**9  # pictures kept; a bigger frame is not kept; a picture's age limit
PICTURE = re.compile(r"\d+\.jpg")
ASKED, WHY, PRE = 200, 300, 20000  # PRE: how much of a long text is read at all
SLOW_S = 8
SILENT = "no first words in "  # brain/first_word.py: the error that asks the planner again
IGNORED_S = 30  # the same words again this soon after they were ignored (overheard.py) are a problem of their own kind
NOT_FAILURES = (*HIS_STOPS, "command failed or denied")  # his stops; a refusal is recorded where it happens
SOFT = ("slow", "nothing_listed", "he_said_so", "asked_back", "stale_retry")  # a note about the request, not a failed one
FAILED = re.compile(r"(?P<cmd>.*) failed \((?P<err>.*)\); the rest of that turn did not run\.", re.DOTALL)
STALE = "The screen changed before that click; it did not run."
SAID = re.compile(r"(that|it)\s+(didn['’]?t|did\s*not|doesn['’]?t)\s+work|that['’]?s\s+(wrong|not\s+right)|no\s+funcion[oó]|no\s+sirvi[oó]", re.IGNORECASE)
_last: dict[tuple[str, str], float] = {}
_tidied: set[str] = set()
_tidy_thread: threading.Thread | None = None  # the lists whose old rows this process has already cleaned
_typed_at = -1e9  # when any session last typed, or was asked to (monotonic): the Mac has one screen, whichever session fails
_secret = False  # a secret was given or typed since the brain started: it can stay on his screen for good, so no picture is kept from then on
_pool = ThreadPoolExecutor(1, thread_name_prefix="issue-screen")  # one writer, so the event loop never waits on a disk


def refuses(path: str | Path) -> bool:
    """The list is not a plain file we can use (a folder, a link, a pipe, a file we may not read or write): one lstat says so, before any work is tried."""
    try:
        return not stat.S_ISREG(os.lstat(path).st_mode) or not os.access(path, os.R_OK | os.W_OK)
    except OSError:
        return False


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
    return {"error": type(exc).__name__ + at, "message": str(exc)[:PRE] or ("ran past its time limit" if isinstance(exc, TimeoutError) else "")}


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


@contextlib.contextmanager
def _alone(folder: Path, how: int = 0) -> Iterator[None]:
    """One at a time moves or rewrites the list, across processes; how=LOCK_NB: OSError when somebody else is at it."""
    lock = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | how)
        yield
    finally:
        os.close(lock)


@contextlib.contextmanager
def _turn(folder: Path, tries: int = 20) -> Iterator[None]:
    """The lock of `_alone` if it comes free within a tenth of a second, else none: a problem is written either way."""
    lock = os.open(folder, os.O_RDONLY)
    try:
        for _ in range(tries):
            with contextlib.suppress(BlockingIOError):
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            time.sleep(0.005)
        yield
    finally:
        os.close(lock)


def _trim(path: Path) -> None:
    """Past MAX_BYTES the list becomes issues.old.jsonl. One writer does it; one that finds it busy just appends."""
    with contextlib.suppress(OSError), _alone(path.parent, fcntl.LOCK_NB):
        if path.stat().st_size > MAX_BYTES:
            os.replace(path, path.with_suffix(".old.jsonl"))


def _tidy(path: Path) -> None:
    """Once in this process, off the request's way: every old row of the list (and of issues.old.jsonl) is cleaned with the same function,
    in a new file renamed over it. A bad file skips it; the rows are cleaned again whenever they are read."""
    global _tidy_thread
    if str(path) not in _tidied:
        _tidied.add(str(path))
        _tidy_thread = threading.Thread(target=_rewrite_all, args=(path,), daemon=True)
        _tidy_thread.start()


def _rewrite_all(path: Path) -> None:
    with contextlib.suppress(OSError), _alone(path.parent):  # never while a trim moves one to the other: every row would be there twice
        for part in (path.with_suffix(".old.jsonl"), path):
            _rewrite(part)


def _rewrite(part: Path) -> None:
    with contextlib.suppress(OSError), os.fdopen(_open(part, os.O_RDONLY), "rb") as fh:
        raw = fh.read()
        out = b"".join(json.dumps(clean_row(row)).encode() + b"\n" for row in _rows(raw))
        if out == raw:
            return
        tmp = part.with_name(f"{part.name}.{os.getpid()}.tmp")
        _rm(tmp)
        fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as new:
            new.write(out + b"".join(json.dumps(clean_row(r)).encode() + b"\n" for r in _rows(fh.read())))  # what was appended while this ran
            new.flush()
            os.fsync(new.fileno())
        os.replace(tmp, part)


def _rows(raw: bytes) -> list[dict[str, Any]]:
    """The lines of a file that are rows; a torn or foreign line is not."""
    found: list[dict[str, Any]] = []
    for line in raw.splitlines():
        with contextlib.suppress(ValueError, RecursionError):
            if isinstance(row := json.loads(line), dict):
                found.append(row)
    return found


def write(path: str | Path, entry: dict[str, Any]) -> None:
    """Append one line in one write, cleaned (issues_clean.py): no channel can forget it. A torn last line is closed first; a big file becomes issues.old.jsonl."""
    path = Path(path)
    if refuses(path):
        return
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    _trim(path)
    with _turn(path.parent):  # the cleaning of old rows puts a new file in this one's place: a line written meanwhile would go with the old one
        fd = _open(path, os.O_CREAT | os.O_RDWR | os.O_APPEND)
        try:
            size = os.fstat(fd).st_size
            torn = size > 0 and os.pread(fd, 1, size - 1) != b"\n"
            os.write(fd, (b"\n" if torn else b"") + json.dumps(clean_row(entry)).encode() + b"\n")
        finally:
            os.close(fd)
    _tidy(path)  # after the line, so the first one never waits for it


def _rm(file: Path) -> None:
    with contextlib.suppress(OSError):
        file.unlink()


def _fill(fd: int, file: Path, jpeg: bytes) -> None:
    """On the writer thread: the picture's bytes (a failed write leaves no file), then only the newest KEEP stay, none older than a week."""
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(jpeg)
    except OSError:
        _rm(file)
    with contextlib.suppress(OSError):
        cutoff = time.time_ns() - WEEK_NS  # a picture's name is its time
        names = sorted(e.name for e in os.scandir(file.parent) if PICTURE.fullmatch(e.name) and e.is_file(follow_symlinks=False))
        keep = [n for n in names if int(n[:-4]) >= cutoff][-KEEP:]
        for name in set(names) - set(keep):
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


def screen_of(path: str | Path, row: dict[str, Any], key: str = "screen") -> str:
    """The picture a line points at, only if it is a plain file in this list's folder: a line is data, its path is never followed."""
    name = Path(str(row.get(key) or "")).name
    file = Path(path).with_suffix("") / name
    with contextlib.suppress(OSError):
        st = file.lstat()  # not a link, not a hard link to some other file
        if PICTURE.fullmatch(name) and stat.S_ISREG(st.st_mode) and st.st_nlink == 1:
            return str(file)
    return ""


def record(path: str | Path, kind: str, why: str, *, app: str = "", asked: str = "", run: str = "", elements: int | None = None,
           t: float | None = None, jpeg: bytes | None = None, before: bytes | None = None, sent: list[Any] | None = None,
           took: float | None = None) -> None:
    """Add one problem to the list; a repeat inside REPEAT_S is dropped. Its caller (Watcher.observe) swallows every error."""
    if refuses(path):
        return
    row = clean_row({"kind": kind, "why": why[:PRE], "asked": asked[:PRE], "app": app[:PRE]})  # cleaned before the cut, so half of a secret cannot stay
    why, asked, app = row["why"], row["asked"], row["app"]
    key, now = (str(path), fingerprint(kind, app, why)), time.monotonic()
    if now - _last.get(key, -REPEAT_S) < REPEAT_S:
        return
    shot, first = (_picture(Path(path), j) if j else "" for j in (jpeg, before))  # a picture that fails only leaves the line without one
    more = {"before": first, "sent": sent, "took": took} if sent is not None else {}
    write(path, {"at": _stamp(), "build": build(), "from": "engine", "kind": kind, "app": app, "asked": asked,
                 "why": why, "run": run, "elements": elements, "t": t, "screen": shot, **more})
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
                        rows.append(clean_row(row))  # a line the app wrote, or an older version did, is cleaned as it is read
    return rows


def open_problems(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Open problems, newest first. A fixed mark closes everything before it; a later line opens it again."""
    found: dict[str, dict[str, Any]] = {}
    for row in rows:
        r = {k: str(row.get(k) or "") for k in ("id", "app", "why", "asked", "run")}  # any type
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
    shots = [screen_of(path, o, k) for p in open_problems(load(path)) if p["id"] == pid for o in p["occurrences"] for k in ("screen", "before")]
    write(path, {"at": _stamp(), "kind": "fixed", "id": pid, "note": note})
    for shot in filter(None, shots):
        _rm(Path(shot))


class Watcher:
    """Reads the events one session's Telemetry writes and records the failures among them."""

    def __init__(self, path: str | Path, run: str, screen: Callable[[], Frame | None] | None = None) -> None:
        self.path, self.run, self.screen, self.lock = Path(path), run, screen, threading.Lock()  # screen: the newest frame, if any
        if not build.cache_info().currsize and not refuses(self.path):
            threading.Thread(target=build, daemon=True).start()  # the first failure would wait for git on the event loop
        self.asked = self.app = self.up = ""  # up: the app the client says is in front now
        self.no_shot = False  # this request involved typing: no picture of his screen
        self.prev: tuple[str, float] = ("", -1e9)  # the last request, and when it ended
        self.heard = False  # the last request was ignored (overheard.py)
        self.typed: set[str] = set()
        self.mark = self.prev_mark = ""  # what this request and the last one were, if their words are not kept: he gave a secret, he dictated text
        self.start = self.turn_t = 0.0
        self.new = self.empty = self.hit = self.typing = self.stale = False
        self.thrown = 0  # answers thrown away in this request
        self.truth = Truth(self._truth)  # a request called done that did nothing (truth.py)
        self.handlers = {"task_start": self._start, "turn": self._turn, "turn_done": self._turn_done, "interrupt": self._interrupt, "timing": self._timing,
                         "refusal": self._refusal, "provider_error": self._provider_error, "provider_retry": self._retry, "task_failed": self._task_failed,
                         "run_done": self._done}

    def observe(self, rec: dict[str, Any]) -> None:
        with contextlib.suppress(Exception), self.lock:
            if refuses(self.path):  # nothing can be written: no picture, no step, no thread is worked at
                return
            if handler := self.handlers.get(rec.get("type")):
                handler(rec)

    def frame(self, f: Frame) -> None:
        """A frame whose changed boxes just arrived."""
        with contextlib.suppress(Exception), self.lock:
            self.truth.frame(f)

    def front(self, app: str) -> None:
        """The app now in front, as the client says."""
        self.up = app

    def _truth(self, kind: str, why: str, req: Any, asked: str | None = None) -> None:
        """An entry for a request that was called done and did nothing, with its pictures, steps and time."""
        s = req.shown
        lines = s.get("lines") or []
        hide = _secret or s.get("no_shot", False) or password_app(s.get("app", "")) or password_app(self.up)  # this picture was taken at the start: hide it as the later one is
        record(self.path, kind, scrub(why, *self.typed), app=scrub(s.get("app", self.app), *self.typed), asked=s.get("asked", "") if asked is None else asked, run=self.run,
               t=req.end, jpeg=None if hide else self._jpeg({"t": self.truth.now}), before=None if hide else req.before, took=s.get("took"),
               sent=[{"line": redact(line), "sent": x.sent, "replied": x.replied} for line, x in zip(lines, req.steps, strict=False)])

    def _timing(self, rec: dict[str, Any]) -> None:
        if typed := typed_in(str(rec.get("command") or "")):
            self._typing(*typed)  # a local run's `type` line: its words are not kept, nor a picture
        self.truth.step(rec)
        if (req := self.truth.cur) and req.kind:  # a local run ends with no run_done: what its entry will carry is set as its steps come
            lines = [x.verb if self.typing else scrub(x.line, *self.typed) for x in req.steps]
            req.shown = {"app": self.up or self.app, "no_shot": self.no_shot, "took": round(rec["t"] - self.start, 1), "lines": lines}

    def _note(self, kind: str, why: str, rec: dict[str, Any], asked: str | None = None, elements: int | None = None) -> None:
        self.hit = self.hit or kind not in SOFT
        if kind not in SOFT:
            self.truth.failed()
        record(self.path, kind, scrub(why, *self.typed), app=scrub(self.app, *self.typed), asked=self.mark if asked is None and self.mark else scrub(self.asked if asked is None else asked, *self.typed),
               run=self.run, elements=elements, t=rec.get("t"), jpeg=self._jpeg(rec))

    def _jpeg(self, rec: dict[str, Any]) -> bytes | None:
        """The newest screen frame, if it is fresh and he was not typing in this request or just before it: what he typed is on the screen."""
        now = rec.get("t")
        if _secret or self.screen is None or self.no_shot or now is None or time.monotonic() - _typed_at < SHOT_S or password_app(self.up) or password_app(self.app):
            return None
        with contextlib.suppress(Exception):  # a failing frame source only loses the picture
            if (frame := self.screen()) and now - frame.t <= SHOT_S:
                return frame.jpeg
        return None

    def _hush(self) -> None:
        global _typed_at
        self.no_shot, _typed_at = True, time.monotonic()

    def _typing(self, *typed: str, secret: bool = False) -> None:
        global _secret
        gave = secret or any(redact(t) != t for t in typed)
        _secret = _secret or gave  # a key typed into an editor stays on the screen
        self.mark = GAVE if gave else self.mark or DICTATED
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
        self.start, self.new, self.empty, self.hit, self.typing, self.asked, self.mark, self.thrown = rec["t"], True, False, False, False, "", "", 0
        self.typed, self.no_shot = set(), False  # one request's typing is not another's (_typed_at still holds back the next few seconds)
        if rec.get("instant") == "type":
            self._typing()
        self.truth.begin(rec["t"], str(rec.get("mode")), str(rec.get("instant") or ""), self._jpeg(rec))

    def _turn(self, rec: dict[str, Any]) -> None:
        ctx, elements = rec.get("context") or "", rec.get("elements")
        self.turn_t, self.stale = rec["t"], False  # the next turn repairs a stale click
        said = ctx.split("\n", 1)[0].partition(": ")[2]
        if mark := request_kind(said):
            self._typing(*(secret_words(said) if mark == GAVE else ()), secret=mark == GAVE)  # he gives a secret or dictates text: nothing of the request is kept, nor (for a secret, from now on) a picture
        elif NUMBERS.search(said):
            self._hush()  # a number: no picture, though nothing was typed yet
        self.asked = "" if self.typing else NUMBERS.sub("…", redact(said))[:ASKED]
        self.app = (re.findall(r"\nFront app: (.*)", ctx) or [""])[-1].strip()  # the last one: the request and the screen can hold one too
        before, ended = self.prev
        if rec.get("turn") == 1 and self.heard and rec["t"] - ended < IGNORED_S and re.findall(r"\w+", self.asked.lower()) == re.findall(r"\w+", before.lower()):
            self._note("ignored_him", f"he said it again {rec['t'] - ended:.0f} s after it was ignored", rec, asked=self.prev_mark or before)
        if rec.get("turn") == 1 and before and rec["t"] - ended < 120 and SAID.search(self.asked):
            self._note("he_said_so", self.prev_mark or before, rec, asked=self.prev_mark or before)
        elif rec.get("turn") == 1:
            self.truth.said(self.asked, rec["t"])
        if not elements and self.app and not self.empty:  # None: no list arrived; 0: an empty one
            self.empty = True
            counts = f" ({rec['nothing']})" if rec.get("nothing") else ""  # the client's counts, no titles or page text
            self._note("nothing_listed", ("no element list arrived for " if elements is None else "no elements were listed in ") + self.app + counts,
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
            self.stale, self.thrown = True, self.thrown + 1
            if self.thrown == 2:  # two answers thrown away in one request: he felt it, though a later one ran
                self._note("step_failed", "stale_target: " + STALE, rec)
        elif reason == TOOK_OVER:
            self.truth.over(rec["t"])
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

    def _retry(self, rec: dict[str, Any]) -> None:
        """The first words did not come in time and the request was asked again: a note, so the wait is not invisible."""
        if str(rec.get("error")).startswith(SILENT):
            self._note("slow", f"no first words for {rec['error'][len(SILENT):]}, asked again", rec)

    def _task_failed(self, rec: dict[str, Any]) -> None:
        """The task ended on an exception; a typing task keeps only its type and line, its message may quote him."""
        if not self.hit:  # a provider error was already listed in its turn
            said = "" if self.typing else rec.get("message")
            self._note("request_failed", f"{rec.get('error')}{': ' + said if said else ''}", rec)

    def _done(self, rec: dict[str, Any]) -> None:
        self.prev, self.prev_mark = (self.asked, rec["t"]), self.mark
        status, why = rec.get("status"), str(rec.get("error") or rec.get("summary") or rec.get("status"))
        self.heard = status == "done" and said_not_for_me(rec.get("summary"))
        failed = status in ("error", "timeout", "max_turns", "unverified")
        if (failed or status == "stopped" and why not in NOT_FAILURES) and not self.hit:
            self._note("request_failed", why, rec)
        elif status == "asked" and not self.hit:  # it ended asking him back: often words cut off or misheard
            self._note("asked_back", why, rec)
        if self.thrown == 1 and not self.stale:  # one click a later turn repaired: a note, so it is not invisible
            self._note("stale_retry", "a click found the screen changed; a later turn redid it", rec)
        self._settle(rec)
        lines = [x.verb if self.typing else scrub(x.line, *self.typed) for x in (self.truth.cur.steps if self.truth.cur else ())]
        self.truth.finish(rec, {"asked": self.mark or self.asked, "app": self.app, "no_shot": self.no_shot, "took": round(rec["t"] - self.start, 1), "lines": lines})
