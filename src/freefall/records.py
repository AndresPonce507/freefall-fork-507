"""What a run record keeps. Telemetry writes every event through `Cleaner`, so no event can forget it; old files are cleaned by the engine when it starts.

Kept: his ordinary words, the app, the screen's text (names and titles), the steps with their verbs and fields, verdicts, sizes and times.
Gone: keys, tokens, card and long numbers, what follows "password is" and its kin, the words of a `type` step (its field and length stay:
`type in "Message" "…" (42 characters)`), the value of a text field. A request that gives a secret or dictates a message keeps only its kind,
and its later events keep their codes, not their sentences.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import stat
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

from .issues import FAILED
from .issues_clean import GAVE, TYPED, clean, request_kind, secret_words, typed_line
from .redact import configured_secrets

_Q = r'"(?:[^"\\\n]|\\.)*"'
STEP = re.compile(r"(?:^|(?<=[:;(`])|(?<=[-*•>`] )|(?<=\d[.)] ))[ ]*(?P<verb>type|write)\b(?P<head>(?:\s+#\d+)?(?:\s+in\s+" + _Q + r")?)(?:\s+\"(?P<text>(?:[^\"\\\n]|\\.)*)\")?", re.IGNORECASE | re.MULTILINE)
SAYS = re.compile(r'^(\s*(?:say|note|done|task add)\s+)".*', re.MULTILINE)  # the model's own words back to him
BOX = r"#\d+ (?:textfield|textarea|searchfield|combobox|securetextfield)"  # the elements a person types into
NAME = re.compile(rf"({BOX} )({_Q})")  # a text box named by what is in it: a sentence is no label
FIELD = re.compile(rf"({BOX}(?: " + _Q + r")? = )\"((?:[^\"\\\n]|\\.)*)\"(?= (?:\(disabled\) )?@)")
BLOB = re.compile(r"\w{120,}")  # no word is this long; a scan of one could take a long time
CODE = re.compile(r"[\w.#:-]{1,60}(?: at [\w.#:-]{1,60})?")
HIS_WORDS = ("Task:", "User asks:", "User said", "Notes:", "Feedback:")  # the lines of a context that carry what he said
ECHO = ("provider_error", "provider_retry", "decision_error", "task_failed", "run_done")  # a provider's error repeats the request: no quoted text stays
KEPT = ("type", "status", "kind", "verdict", "backend", "provider", "decider", "version", "mode")  # fields whose words are the app's own
KEPT_BY = {"turn_done": ("text",), "timing": ("command",), "rejected": ("raw",), "background_refused": ("line",), "guide_refused": ("line",), "after_done": ("raw",)}
TYPED_MIN = 5  # what was typed is taken out of later sentences if it is this long
RECORD = re.compile(r"(?:s_[0-9a-f]{32}|\d{8}-\d{6}-[0-9a-f]{6})\.jsonl")  # the names Telemetry gives; nothing else in a folder is touched
KEEP_S, KEEP_NEWEST, QUIET_S = 14 * 86400, 5, 600  # records older than this go, never the newest five; one written this lately may be in use
_started: set[str] = set()
_thread: threading.Thread | None = None


def _unescape(text: str) -> str:
    return re.sub(r"\\(.)", lambda m: "\n" if m[1] == "n" else m[1], text)


def _code(why: str) -> str:
    """The reason's code (what stands before the first ": "), or "" when it is a sentence."""
    head = why.partition(": ")[0]
    return head if CODE.fullmatch(head) else ""


class Cleaner:
    """One session's events, cleaned one by one: it remembers what the current request is and what was typed."""

    def __init__(self) -> None:
        self.kind = ""  # he gave a secret / he dictated text, or "" for an ordinary request
        self.typed: deque[str] = deque(maxlen=20)
        self.keys: list[str] = []
        self.seen: dict[str, str] = {}  # context lines already cleaned
        self.seen_keys: list[str] = []
        self.event_type = ""

    def event(self, rec: dict[str, Any]) -> dict[str, Any]:
        self.event_type = str(rec.get("type"))
        self.kind = "" if self.event_type == "task_start" else self.kind
        self.keys = configured_secrets()
        return {k: self.walk(k, v) for k, v in rec.items()}

    def walk(self, key: str, value: Any) -> Any:
        if isinstance(value, str):
            return self.text(key, BLOB.sub("…", value))
        if isinstance(value, dict):
            return {k: self.walk(k, v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.walk(key, v) for v in value]
        return value if value is None or isinstance(value, (bool, int, float)) else self.text(key, str(value))

    def text(self, key: str, s: str) -> str:
        if key == "context" and self.event_type == "turn":
            return self.context(s)
        s = self.steps(s)
        if self.kind and key not in KEPT and key not in KEPT_BY.get(self.event_type, ()):
            m = FAILED.fullmatch(s)
            return f"{clean(m['cmd'], typed=False, keys=self.keys)} failed ({_code(m['err'])})" if m else _code(s)
        s = SAYS.sub(r'\1"…"', s) if self.kind else s
        return clean(self.scrub(s), plain=self.event_type not in ECHO, typed=False, keys=self.keys)

    def steps(self, s: str) -> str:
        """`type` steps keep their verb, field and length; the words are remembered so a later echo of them goes too."""
        out, pos = [], 0
        while m := STEP.search(s, pos):
            out.append(s[pos : m.start("verb")])
            if m["text"] is None:  # not the grammar: the whole line goes the way a line of the list goes
                line = TYPED.match(s, m.start("verb"))
                out.append(typed_line(line, s))
                pos = line.end()
                continue
            words = _unescape(m["text"])
            if len(words) >= TYPED_MIN:
                self.typed.append(words)
            out.append(m[0][m.start("verb") - m.start() :] if m["text"] == "…" else f'{m["verb"]}{m["head"]} "…" ({len(words)} character{"" if len(words) == 1 else "s"})')
            pos = m.end()
        return "".join(out) + s[pos:]

    def scrub(self, s: str) -> str:
        """What was typed, if it shows up in a sentence."""
        for words in self.typed:
            if words.lower() in s.lower():
                s = re.sub(re.escape(words), "…", s, flags=re.IGNORECASE)
        return s

    def context(self, s: str) -> str:
        """What the model was shown: his request (or only its kind), the screen's text as it is, a text field's value only by its length."""
        said = [p.strip() for line in s.split("\n", 8)[:8] if line.startswith(HIS_WORDS[:3]) for p in line.partition(":")[2].split(" | ")]
        self.kind = self.kind or request_kind(" ".join(said))
        if self.kind:
            self.typed.extend(p for p in said if len(p) >= TYPED_MIN)  # his sentence, wherever else it shows (a window's title)
            self.typed.extend(secret_words(" ".join(said)) if self.kind == GAVE else ())
        if len(self.seen) > 4000 or self.seen_keys != self.keys:
            self.seen, self.seen_keys = {}, self.keys
        lines = s.split("\n")
        self.learn([line for line in dict.fromkeys(lines) if line not in self.seen])
        return "\n".join(self.show(line) for line in lines)

    def learn(self, fresh: list[str]) -> None:
        """The lines not seen before, cleaned together: a screen repeats itself from turn to turn, so each distinct line is cleaned once."""
        field = lambda m: m[0] if m[2] in ("", "…") else f'{m[1]}"…" ({len(_unescape(m[2]))} characters)'
        label = lambda m: m[0] if len(m[2]) <= 42 and m[2].count(" ") < 4 else f'{m[1]}"…" ({len(_unescape(m[2])) - 2} characters)'
        ready = [NAME.sub(label, FIELD.sub(field, self.steps(line))) for line in fresh]
        done = clean("\n".join(ready), typed=False, keep=True, keys=self.keys).split("\n")
        if len(done) != len(ready):  # a pattern spanned lines: one by one
            done = [clean(line, typed=False, keep=True, keys=self.keys) for line in ready]
        self.seen.update(zip(fresh, done))

    def show(self, line: str) -> str:
        if self.kind and line.startswith(HIS_WORDS):
            return f"{line.partition(':')[0]}: ({self.kind})"
        return self.scrub(self.seen[line]) if self.kind else self.seen[line]


def blank(value: Any) -> Any:
    """An event that could not be cleaned, with every word taken out."""
    if isinstance(value, dict):
        return {k: blank(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [blank(v) for v in value]
    return value if value is None or isinstance(value, (bool, int, float)) else "…"


def start(folder: Path) -> None:
    """Once per engine and folder, in the background: old records go, the others are cleaned, modes are fixed."""
    global _thread
    if str(folder) not in _started:
        _started.add(str(folder))
        _thread = threading.Thread(target=_tidy, args=(folder,), daemon=True)
        _thread.start()


def _tidy(folder: Path) -> None:
    with contextlib.suppress(OSError):
        dfd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)  # never through a link
        try:
            with os.scandir(dfd) as it:
                entries = list(it)
            files = [e for e in entries if RECORD.fullmatch(e.name) and e.is_file(follow_symlinks=False)]
            if len(files) == len(entries):  # a folder of nothing but records is ours
                with contextlib.suppress(OSError):
                    os.fchmod(dfd, 0o700)
            for n, e in enumerate(sorted(files, key=lambda e: (e.stat(follow_symlinks=False).st_mtime_ns, e.name), reverse=True)):
                with contextlib.suppress(OSError):
                    _one(dfd, e.name, n >= KEEP_NEWEST)
        finally:
            os.close(dfd)


def _one(dfd: int, name: str, may_go: bool) -> None:
    """One record that nobody has open: owner-only, deleted when old, cleaned when an older version wrote it."""
    with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd), "rb") as fh:
        st = os.fstat(fh.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_nlink > 1:
            return
        os.fchmod(fh.fileno(), 0o600)
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)  # an engine holds its file; this one is its own
        if may_go and time.time() - st.st_mtime > KEEP_S:
            os.unlink(name, dir_fd=dfd)
        elif time.time() - st.st_mtime > QUIET_S:
            _rewrite(dfd, name, fh.read(), st)


def _rewrite(dfd: int, name: str, raw: bytes, st: os.stat_result) -> None:
    """The record cleaned in a new file, renamed over it: a crash leaves the old one whole. A line that cannot be read is dropped."""
    cleaner, out = Cleaner(), []
    for line in raw.splitlines():
        with contextlib.suppress(ValueError, RecursionError):
            if isinstance(rec := json.loads(line), dict):
                out.append(json.dumps(cleaner.event(rec), default=str).encode() + b"\n")
    if b"".join(out) == raw:
        return
    tmp = name + ".tmp"
    with contextlib.suppress(FileNotFoundError):
        os.unlink(tmp, dir_fd=dfd)
    with os.fdopen(os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600, dir_fd=dfd), "wb") as new:
        new.write(b"".join(out))
        new.flush()
        os.utime(new.fileno(), ns=(st.st_atime_ns, st.st_mtime_ns))  # its age stays, so it still goes when it is old
        os.fsync(new.fileno())
    os.replace(tmp, name, src_dir_fd=dfd, dst_dir_fd=dfd)
