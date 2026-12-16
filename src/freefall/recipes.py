"""Learned recipes: a run that worked, replayed by its words next time.

Only named and keyboard steps are kept (`open "Notes"`, `press cmd+n`,
`press "Reply"`). Typed text, coordinates and element ids (`#N`) are refused.
The file is plain JSON, readable by its owner only, and a broken file reads as no recipes.

Two runs in one app whose words differ in one place, with the same steps except for
that name, are one task with a blank: a third name fills it (`Recipes.fill`).
"""
from __future__ import annotations

import contextlib
import functools
import json
import os
import re
import stat
import tempfile
import unicodedata
from collections.abc import Sequence
from pathlib import Path

from .brain.names import Named, _own_key, named
from .commands import Command, _unquote, element_name, element_role, parse_line, quote
from .elements import ACTIONABLE, ElementTable
from .instant import without_fillers
from .issues_clean import GAVE, request_kind
from .textfold import fold

MAX_RECIPES = 500
# The whole line must be one step: the parser ignores words after a single key.
_STEP = re.compile(r'press [^#\s]\S*|open "[^"]+"')
_QUOTED = re.compile(r'"(?:[^"\\]|\\.)*"')
_SLOT = "\0"  # where a blank task has its name
_BLANK_WORDS = 4  # a blank is 1 to 4 words
_SHORT_NAME = 3  # a name he did not say, longer than this or with a digit, is page text that changes
_POSSESSIVE = re.compile(r"['\u2019]s$", re.IGNORECASE)  # "Ana's chat" names Ana
_CHORD = frozenset({"cmd", "rightcmd", "control", "rightcontrol", "option", "rightoption"})
# A symlink must not be followed, and a FIFO must not block the read.
_NO_FOLLOW = getattr(os, "O_NOFOLLOW", 0)
_NONBLOCK = getattr(os, "O_NONBLOCK", 0)


def _key(text: str) -> str:
    """Case, punctuation and spacing do not count; an emoji does."""
    s = text.casefold()
    if s.isascii():
        s = re.sub(r"[^\w\s]", " ", s)
    else:
        s = "".join(c if _part(c) or c.isspace() else " " for c in s)
    return " ".join(s.split())


@functools.lru_cache(maxsize=4096)
def _ask(text: str) -> str:
    """`_key` of his words without the fillers around them: "um, can you open the inbox please" is "open the inbox"."""
    return _key(without_fillers(_key(text)))


def _part(c: str) -> bool:
    """A letter, digit, emoji or the mark of one: what a name is made of."""
    return c.isalnum() or c in "_\u200d" or (c not in "^`" and unicodedata.category(c) in ("So", "Sk", "Mn"))


def _trim(name: str) -> str:
    """The name without the punctuation around it; case and accents stay."""
    lo = next((i for i, c in enumerate(name) if _part(c)), len(name))
    hi = len(name) - next((i for i, c in enumerate(reversed(name)) if _part(c)), len(name))
    return name[lo:hi]


@functools.lru_cache(maxsize=4096)
def _fold(text: str) -> str:
    """`_key`, and accents do not count either."""
    if not text.isascii():
        text = fold(text)
    return _key(text)


@functools.lru_cache(maxsize=4096)
def _secret(text: str) -> bool:
    """A request that gives a secret is never learned, and one learned before is no longer read."""
    return request_kind(text) == GAVE


def _types_text(cmd: Command) -> bool:
    """A printable key with no cmd, control or option types a visible character."""
    keys = cmd.args["keys"] if cmd.verb == "press" else ()
    return any(len(k) == 1 or k == "space" for k in keys) and _CHORD.isdisjoint(keys)


def steps(lines: Sequence[object]) -> tuple[str, ...] | None:
    """The lines as the command grammar writes them, or None when any line is
    not a named or keyboard step (typed text, coordinates, `#N`, prose)."""
    out = []
    for line in lines:
        if isinstance(line, str) and (n := named(line)) is not None:
            if n.verb == "type":
                return None  # `type in` writes text
            out.append(f"{n.verb} {n.role + ' ' if n.role else ''}{quote(n.name)}")
            continue
        cmd = parse_line(line) if isinstance(line, str) else None
        if not isinstance(cmd, Command) or not _STEP.fullmatch(cmd.raw) or _types_text(cmd):
            return None
        out.append(cmd.raw)
    return tuple(out) or None


def _stale(lines: Sequence[str], text: str) -> bool:
    """A press on a long or numbered name he never said: a headline or a count that is not there tomorrow."""
    said = f" {_fold(text)} "
    for line in lines:
        n = named(line)
        if n and n.verb == "press" and (len(n.name.split()) > _SHORT_NAME or any(c.isdigit() for c in n.name)) \
                and f" {_fold(n.name)} " not in said:
            return True
    return False


def _inner(quoted: str) -> str:
    return quoted[1:-1] if "\\" not in quoted else _unquote(quoted)


def _pattern(lines: Sequence[str], name: str) -> tuple[str, ...] | None:
    """The lines with each quoted name that is `name` made a slot; None when no line has it."""
    if any(_SLOT in line for line in lines):
        return None
    swap = lambda m: _SLOT if _fold(_inner(m[0])) == name else m[0]
    out = tuple(_QUOTED.sub(swap, line) for line in lines)
    return out if any(_SLOT in line for line in out) else None


def _task(pattern: tuple[str, ...], name: str) -> tuple[tuple[str, ...], int] | None:
    """The steps with `name` in the slots and the first step that has one; None when they are not allowed."""
    kept = steps([line.replace(_SLOT, quote(name)) for line in pattern])
    slots = [i for i, line in enumerate(pattern) if _SLOT in line]
    if kept is None or any((n := named(kept[i])) and _own_key(n) for i in slots):
        return None  # a name that reads as a key (`Escape`, `cmd+q`) is not a name
    return kept, slots[0]


def _whole(n: Named, table: ElementTable) -> bool:
    """Exactly one enabled element is called by his whole words: its name, or what comes before
    the first comma or line break of it (`Ana Ruiz, see you at five`); never a name that only starts with them."""
    want = n.name.casefold()
    return 1 == sum(
        el.get("role") in ACTIONABLE and (n.role is None or element_role(el) == n.role)
        and el.get("enabled") is not False
        and want in ((name := element_name(el).casefold()), re.split(r"[,\n]", name, maxsplit=1)[0].strip())
        for el in table.elements.values())


class Recipes:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._seen: tuple[tuple, list] | None = None  # what the file looked like, and what it held
        if any(isinstance(e, dict) and isinstance(e.get("text"), str) and _secret(e["text"]) for e in self._read()):
            with contextlib.suppress(OSError):
                self._write(self._entries())  # a request that gave a secret, learned before, is gone from the file too

    def find(self, text: str, app: str) -> tuple[str, ...] | None:
        key = (_key(app), _ask(text))
        for entry in self._raw():
            if (entry["app"], _ask(entry["text"])) == key and (kept := steps(entry["lines"])):
                return kept
        return None

    def fill(self, text: str, app: str, table: ElementTable | None = None) -> tuple[str, ...] | None:
        """The steps of the one blank task `text` fits, with its name as he said it now.

        None when no blank task fits, two do, or the name is not on `table` (the list now).
        A blank in the first step, an `open`, needs no list. It never waits.
        """
        raws = without_fillers(text).split()
        ask = [(w, i) for i, tok in enumerate(raws) for w in _fold(tok).split()]
        words = [w for w, _ in ask]
        found = set()
        for (p, q, pattern), names in self._blanks(_key(app), words).items():
            name = _POSSESSIVE.sub("", _trim(" ".join(raws[ask[p][1] : ask[len(ask) - q - 1][1] + 1])))
            if len(names) > 1 and name and (task := _task(pattern, name)):
                found.add(task)
        if len(found) != 1:
            return None
        kept, slot = found.pop()
        if slot == 0 and kept[0].startswith("open "):
            return kept
        n = named(kept[slot])
        return kept if table is not None and n and _whole(n, table) else None

    def _blanks(self, app: str, ask: list[str]) -> dict[tuple, set[str]]:
        """Blank tasks the words fit: (words kept before, after, steps with a slot) -> the names of the runs."""
        out: dict[tuple, set[str]] = {}
        for e in self._raw():
            if e["app"] != app:
                continue
            text = _fold(e["text"])
            have = text.split()
            for name in {_fold(_inner(m[0])) for line in e["lines"] for m in _QUOTED.finditer(line)}:
                size = len(name.split())
                if not 1 <= size <= _BLANK_WORDS or name not in text:
                    continue
                for p in range(len(have) - size + 1):
                    q = len(have) - p - size
                    if (have[p : p + size] == name.split() and 1 <= len(ask) - p - q <= _BLANK_WORDS
                            and ask[:p] == have[:p] and ask[len(ask) - q :] == have[len(have) - q :]
                            and (pattern := _pattern(e["lines"], name))):
                        out.setdefault((p, q, pattern), set()).add(name)
        return out

    def learn(self, text: str, app: str, lines: Sequence[str]) -> bool:
        kept = steps(lines)
        key = (_key(app), _ask(text))
        if kept is None or not all(key) or _secret(text) or _stale(kept, text):
            return False
        entries = [e for e in self._entries() if (e["app"], _ask(e["text"])) != key]
        entries.append({"app": key[0], "text": key[1], "lines": kept})
        self._write(entries[-MAX_RECIPES:])
        return True

    def forget(self, text: str, app: str) -> None:
        key = (_key(app), _ask(text))
        entries = self._entries()
        kept = [e for e in entries if (e["app"], _ask(e["text"])) != key]
        if len(kept) != len(entries):
            self._write(kept)

    def items(self) -> list[tuple[str, str, tuple[str, ...]]]:
        """What it has learned, oldest first: the app, his words and the steps."""
        return [(e["app"], e["text"], e["lines"]) for e in self._entries()]

    def forget_all(self, text: str) -> int:
        """Forget `text` in every app; how many tasks went."""
        entries = self._entries()
        kept = [e for e in entries if _ask(e["text"]) != _ask(text)]
        if len(kept) != len(entries):
            self._write(kept)
        return len(entries) - len(kept)

    def _entries(self) -> list[dict]:
        """Every entry whose steps are still allowed."""
        out = []
        for raw in self._raw():
            if (kept := steps(raw["lines"])) is not None:
                out.append({"app": raw["app"], "text": raw["text"], "lines": kept})
        return out

    def _raw(self) -> list[dict]:
        """Entries of the right shape; their steps are checked when used."""
        return [
            e for e in self._read()
            if isinstance(e, dict) and isinstance(e.get("app"), str) and isinstance(e.get("text"), str)
            and isinstance(e.get("lines"), list) and all(isinstance(x, str) for x in e["lines"]) and not _secret(e["text"])
        ]

    def _read(self) -> list:
        try:
            fd = os.open(self.path, os.O_RDONLY | _NO_FOLLOW | _NONBLOCK)
        except OSError:
            return []
        with os.fdopen(fd, "rb") as fh:
            st = os.fstat(fd)
            # A hard link shares its contents with another file; refuse it too.
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                return []
            stamp = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)  # taken before the read
            if self._seen and self._seen[0] == stamp:
                return self._seen[1]
            try:
                data = json.loads(fh.read())
            except (OSError, ValueError):
                return []
        data = data if isinstance(data, list) else []
        self._seen = (stamp, data)
        return data

    def _write(self, entries: list[dict]) -> None:
        self._seen = None
        folder = self.path.parent
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".recipes-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(entries, fh)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        if os.name == "posix":
            dir_fd = os.open(folder, os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
