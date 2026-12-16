"""Why a request did not finish, in plain words."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .. import instant
from ..providers.base import ProviderError

TOOK_TOO_LONG = "it took longer than allowed, so I stopped"
ENDED = {
    "timeout": TOOK_TOO_LONG,
    "max_turns": "I used every step I had and it was still not finished",
    "unverified": "I did the steps but cannot tell that it worked",
}
CLIENT_WORDS = {
    "open_not_found": "no app or folder by that name",
    "select_failed": "that text cannot be selected there",
    "readback_no_text": "there is no draft to read here",
    "readback_refused": "I do not read a password or a private field aloud",
    "off_target_app": "this session only acts in its target app",
    "stale_target": "the screen changed; try again",
    "no_effect": "the page did not move",
    "mode_unavailable": "that mode is not available",
    "guide_mode": 'Guide mode never acts, and "show me" only points: leave Guide mode or drop "show me" to run it',
    "no_target_app": "I could not find the app to work in",
    "off_target_element": "that is not in the app I am working in",
    "target_changed": "the screen changed while I was working",
    "element_disabled": "that control is switched off right now",
    "no_frame_mapping": "I could not tell where that is on the screen",
    "bad_command": "I could not make sense of that step",
    "no acknowledgement": "the Mac did not answer",
}
UNKNOWN_STEP = "a step could not be done"


@dataclass(frozen=True)
class Problem:
    code: str
    words: str


def plain(text: str) -> str:
    """"ProviderError: Claude is not signed in." -> "Claude is not signed in."."""
    return re.sub(r"^\w*(?:Error|Exception): ", "", text).strip()


def unfinished(title: str, why: str) -> str:
    return f"“{title[:80]}” did not finish: {why}"[:300]


def explain(exc: Exception, title: str = "") -> Problem:
    if isinstance(exc, TimeoutError):
        return Problem("timeout", unfinished(title, TOOK_TOO_LONG))
    if isinstance(exc, instant.InstantError):
        return Problem("instant", str(exc))
    if isinstance(exc, ProviderError):
        return Problem("task", plain(str(exc))[:300])
    return Problem("task", "Freefall hit a problem it did not expect. Try again.")


def step_failure(b) -> str | None:
    """Why the first step that did not run did not, in plain words; None when none failed."""
    bad = next((m for m in getattr(b, "timings", ()) if m.extra.get("error") or m.extra.get("verdict") == "deny"), None)
    if bad is None:
        return None
    if error := bad.extra.get("error"):
        code, _, why = error.partition(": ")
        own = code == "no_effect" and not bad.command.startswith("scroll")  # the volume or a screenshot: its own sentence, not the page's
        return why.rstrip(".") if own and why else CLIENT_WORDS.get(code.split(":")[0], UNKNOWN_STEP if "_" in code and " " not in code else error)  # a raw code is engineer words
    if b.cfg.guide:
        return CLIENT_WORDS["guide_mode"]
    return "you did not say yes" if any("not confirmed" in c for c in b.confirmed) else "blocked by the safety gate"


def not_done(result, failed: str | None, title: str) -> Problem:
    why = failed or (plain(result.error or "") if result.status == "error" else ENDED.get(result.status))
    return Problem(result.status, unfinished(title, why or result.summary or "it was stopped"))
