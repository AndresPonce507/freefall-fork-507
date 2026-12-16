"""freefall issues | issues show <id> | issues fixed <id> "<note>" | issues watch  (each takes --json)."""
from __future__ import annotations

import json
import sys
import time
from collections.abc import Callable
from typing import Any

from .issues import (
    default_path,
    load,
    mark_fixed,
    open_problems,
    screen_of,
)
from .issues_clean import clean, request_kind, scrub, typed_in
from .telemetry import RunRecordError, iter_run

USAGE = 'usage: freefall issues [--json] | issues show <id> [--json] | issues fixed <id> "<note>" [--json] | issues watch'


def register(sub) -> None:
    sp = sub.add_parser("issues", help="list what failed, why, and where its run record is")
    sp.add_argument("words", nargs="*")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_issues)


def _step(e: dict[str, Any]) -> str | None:
    """One line for a run-record event that matters to a failure, or None."""
    x = e.get("extra") or {}
    return {
        "turn": f"turn {e.get('turn')}: {e.get('context')}",
        "timing": f"{e.get('command')} ({x.get('verdict')}{', ' + str(x['error']) if x.get('error') else ''})",
        "interrupt": e.get("reason"),
        "refusal": f"{e.get('kind')}: {e.get('reason')}",
        "run_done": f"{e.get('status')}: {e.get('summary') or e.get('error')}",
    }.get(e["type"])


def _safe(kind: str, line: str, marked: bool) -> str:
    """The run record holds everything; the view cleans it like the list. A request he dictated or gave a secret in shows only its kind, and its steps their codes."""
    label = request_kind(line) if kind == "turn" else ""
    text = clean(line)
    return f"({label})" if label else ": ".join(text.split(": ")[:2]) if marked else text


def _task(run: str, t: float | None) -> list[str]:
    """The steps of the request this problem belongs to, from its run record, with typed text taken out."""
    events: list[dict[str, Any]] = []
    try:
        events.extend(iter_run(run))  # what was read before a torn last line stays
    except OSError:
        return [f"(the run record is gone: {run})"]
    except RunRecordError:
        pass  # a half-written last line: use what was read
    typed = set().union(*(typed_in(str(e.get("text") or e.get("reason") or e.get("command") or "")) for e in events))
    starts = [i for i, e in enumerate(events) if e["type"] == "task_start" and (t is None or e.get("t", 0) <= t)]
    task, out = events[starts[-1] if starts else 0 :], []
    marked = bool(typed) or any(request_kind(str(e.get("context") or "").split("\n", 1)[0]) for e in task if e["type"] == "turn")
    for e in task:
        if (line := _step(e)) is not None:
            out.append(f"  {e['type']}: {_safe(e['type'], scrub(str(line).splitlines()[0], *typed), marked)}")
        if e["type"] == "run_done" and (t is None or e.get("t", 0) >= t):
            break
    return out


def _seen(path, o: dict[str, Any]) -> dict[str, Any]:
    """One occurrence, whole: when, why, what he asked, its run record, both pictures, the steps and how long it took."""
    return {**{k: o.get(k) for k in ("at", "run", "sent", "took")}, **{k: str(o.get(k) or "") for k in ("why", "asked")}, "screen": screen_of(path, o), "before": screen_of(path, o, "before")}


def _show(rows: list[dict[str, Any]], pid: str, as_json: bool) -> int:
    path = default_path()
    found = next((p for p in open_problems(rows) if p["id"] == pid), None)
    if found is None:
        print(f"no open problem {pid}", file=sys.stderr)
        return 1
    shown = [{**_seen(path, o), "kind": o.get("kind"),
              "steps": _task(o["run"], o["t"] if isinstance(o.get("t"), (int, float)) else None) if o.get("run") and isinstance(o["run"], str) else []}
             for o in found["occurrences"]]
    if as_json:
        print(json.dumps({**{k: v for k, v in found.items() if k != "occurrences"}, "occurrences": shown}))
        return 0
    print(f"{pid}  {found['kind']}  {found['app']}  x{found['count']}: {found['why']}")
    for o in shown:
        print(f"\n{o['at']}  asked: {o['asked']}\n  run: {o['run']}\n  screen: {o['screen'] or '-'}", *o["steps"], sep="\n")
    return 0


def _list(rows: list[dict[str, Any]], as_json: bool) -> int:
    path = default_path()
    problems = [{**{k: v for k, v in p.items() if k != "occurrences"}, "occurrences": [_seen(path, o) for o in p["occurrences"][-5:]]} for p in open_problems(rows)]
    if as_json:
        print(json.dumps(problems))
    for p in [] if as_json else problems:
        print(f"{p['id']}  x{p['count']}  {p['kind']}  {p['app'] or '-'}\n  why: {p['why']}\n  asked: {p['asked'] or '-'}\n"
              f"  first {p['first']}  last {p['last']}\n  run: {p['run'] or '-'}")
    if not problems and not as_json:
        print("No open problems.")
    return 0


def watch(path, out: Callable[[str], None], wait: Callable[[], bool]) -> None:
    """One line for each problem that is new since this began, as it is written; `wait` pauses, and says False to stop."""
    seen, stamp = {p["id"] for p in open_problems(load(path))}, None
    while wait():
        try:
            st = path.stat()
        except OSError:
            continue
        if stamp == (stamp := (st.st_mtime_ns, st.st_size)):
            continue
        for p in open_problems(load(path)):
            if p["id"] not in seen:
                seen.add(p["id"])
                out(f"{p['id']}  {p['kind']}  {p['app'] or '-'}: {p['why']}")


def _pause() -> bool:
    time.sleep(1)
    return True


def cmd_issues(args) -> int:
    words, as_json, path = args.words, args.json, default_path()
    if not words:
        return _list(load(path), as_json)
    if words == ["watch"]:
        try:
            watch(path, lambda line: print(line, flush=True), _pause)
        except KeyboardInterrupt:
            pass
        return 0
    if words[0] == "show" and len(words) == 2:
        return _show(load(path), words[1], as_json)
    if words[0] == "fixed" and len(words) == 3:
        if not any(p["id"] == words[1] for p in open_problems(load(path))):
            print(f"no open problem {words[1]}", file=sys.stderr)
            return 1
        mark_fixed(path, words[1], words[2])
        print(json.dumps({"fixed": words[1]}) if as_json else f"fixed {words[1]}")
        return 0
    print(USAGE, file=sys.stderr)
    return 2
