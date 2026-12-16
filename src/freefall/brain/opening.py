"""The messages and pictures of a planner turn.

The early start and `Brain` both build a first turn here, so the answer
written on half a sentence and the one written on the whole sentence were
asked the same way.
"""
from __future__ import annotations

from collections.abc import Sequence

from ..elements import ElementTable
from ..providers.base import Message
from ..types import Frame
from . import settle
from .prompt import build_context, is_named, system_prompt

RAN = "These steps already ran while he was talking: do not repeat them."


def opening(
    task: str,
    frame: Frame,
    table: ElementTable | None,
    *,
    app: str | None,
    cursor_px: tuple[int, int] | None = None,
    ran: Sequence[str] = (),
    frames: Sequence[Frame] = (),
    extra_images: Sequence[Frame] = (),
    look: bool = False,
    turn: int = 1,
    max_turns: int = 12,
    held: str = "none",
    confirmed: Sequence[str] = (),
    feedback: Sequence[str] = (),
    tasks_summary: str = "",
    notes: list[str] | None = None,
    transcript: list[str] | None = None,
    hints: list[str] | None = None,
    dry_run: bool = False,
    space: str = "pixels",
    pointer: bool = False,
    guide: bool = False,
    background: bool = False,
) -> tuple[list[Message], list[Frame]]:
    """`ran`: lines that already ran for these words. `look`: he asked to see the picture.
    `frames`: the frames to send when a picture goes out (default: `frame`)."""
    read = settle.asks_to_read(task)  # a read-out needs the picture and the full texts
    full = read or settle.composes(task)  # a reply answers the whole message on screen
    lines = table.lines(space, read=True) if table and full else []
    crowded = bool(lines) and lines[-1].startswith("(texts left out")  # long texts took the room: the picture carries the places
    show = settle.wants_image(table, frame, guide=guide, look=look or read or settle.spatial(task) or crowded, app=app)
    named = is_named(not show, guide)
    facts = {
        "task": task,
        "frame": frame,
        "turn": turn,
        "max_turns": max_turns,
        "held": held,
        "confirmed": [*(f"{line} (ok)" for line in ran), *confirmed],
        "feedback": [*feedback, *([RAN] if ran else [])],
        "tasks_summary": tasks_summary,
        "notes": notes,
        "transcript": transcript,
        "cursor_px": cursor_px,
        "hints": hints,
        "dry_run": dry_run,
        "space": space,
        "elements_truncated": bool(table and table.truncated),
        "guide": guide,
        "background": background,
        "image": show,
        "app": app,
    }
    # A numbered list stays whenever the answer may use the numbers: a picture, a pointer, a repair (the feedback
    # tells him to press #N), Windows. A turn that only names things gets the names alone.
    bare = named and not feedback
    sent = build_context(**facts, elements=table.lines(space, read=full, bare=bare, pointer=cursor_px) if table else None, bare=bare, task_last=True)
    record = build_context(**facts, elements=table.lines(space, read=read, pointer=cursor_px) if table else None)  # the order and shape its readers look for
    prompt = system_prompt(space, pointer=pointer, elements=bool(table), guide=guide, named=not show)
    return [Message("system", prompt), Message("user", sent, record, bare)], [*((frames or [frame]) if show else []), *extra_images]
