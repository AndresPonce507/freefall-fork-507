"""A remembered task (recipes.py) replayed on the Mac, and forgotten when he shows it was wrong."""
from __future__ import annotations

from ..brain.steps import looks_of
from ..truth import same_words, shortcut_wrong


def left(ears, h, text: str, *, exact: bool = True) -> tuple[str, ...] | None:
    """The remembered steps still to run for these words, under the app he began in; his first clauses already ran their start."""
    s = ears.s
    if not (app := h.app or s.front):
        return None
    steps = s.recipes.find(text, app) if exact else s.recipes.fill(text, app, ears._screen().table)
    n = len(h.ran_lines)
    return steps[n:] if steps and tuple(h.ran_lines) == steps[:n] else None


async def replay(ears, h, text: str, *, exact: bool) -> bool:
    s = ears.s
    if not (steps := left(ears, h, text, exact=exact)):
        return False
    app = h.app or s.front
    before = looks_of(ears._screen().table)
    if await s.run_local(text, steps):
        ears.shortcut = (text, app, s.clock.now(), before) if exact else None
        return True
    if exact:
        s.recipes.forget(text, app)  # a step failed: Claude takes over, told what ran
    h.ran_lines += s.last_run
    h.turned = True
    return False


def doubt(ears, text: str, stopped: bool) -> None:
    """Only the request right after a shortcut can doubt it: a correction or a stop soon after, or the same words on a screen it left as it was, and it goes."""
    if ears.shortcut is None:
        return
    said, app, ended, before = ears.shortcut
    same = before is not None and same_words(text) == same_words(said) and looks_of(ears._screen().table) == before
    if shortcut_wrong(text, ears.s.clock.now() - ended, stopped, same):
        ears.s.recipes.forget(said, app)
    ears.shortcut = None
