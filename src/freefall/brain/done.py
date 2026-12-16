"""The checks that decide whether a task is finished: is the app in front, and does step_done agree."""
from __future__ import annotations

import re

from ..commands import Command, element_name, element_text
from ..decide import base as dq
from ..elements import ElementTable
from ..overheard import said_not_for_me
from ..truth import changes, share
from ..types import Frame

VALUE_CAP = 190  # the client cuts a value at 200 characters: a value this long may have lost the typed end
PROOF = 0.05  # a click that changed this share of the picture opened or loaded something (a tick box is 0.04%)
ONE_CLICK = re.compile(r"(?:please\s+)?(?:click|press|tap)\b(.+)", re.IGNORECASE)
FILLER = frozenset(["on", "the", "a", "an", "button", "link", "tab", "please", "el", "la", "en", "boton"])
PLACES = frozenset(["first", "second", "third", "fourth", "fifth", "last"])  # a place in a list: Claude chose which one, the name does not say
KINDS = frozenset(["that", "this", "video", "result", "article", "story", "post"])  # what it is: said, not part of the name


BROWSERS = ("safari", "chrome", "firefox", "arc", "edge", "brave", "opera", "vivaldi", "duckduckgo")


def same_app(opened: str, front: str) -> bool:
    """Is `front` (the frontmost app's name) what `open "opened"` asked for?
    Loose: "Chrome" matches "Google Chrome"; a folder opens in Finder; a web address opens in any browser."""
    if opened.strip().lower().startswith(("http://", "https://")):
        return any(b in front.lower() for b in BROWSERS)
    a = opened.strip().lower().removesuffix(".app").strip()
    b = front.strip().lower().removesuffix(".app").strip()
    return bool(a and b) and (a in b or b in a or b == "finder")


def _squash(s: str) -> str:
    return re.sub(r"[\W_]+", "", s).lower()


def _again(table: ElementTable, el: dict) -> dict | None:
    """The one element on `table` with the role and name of `el`; None when none or several."""
    name = element_name(el)
    hits = [e for e in table.elements.values() if name and e["role"] == el["role"] and element_name(e) == name]
    return hits[0] if len(hits) == 1 else None


def _token_in(table: ElementTable, field: dict, text: str) -> bool:
    """True when another element named `text` sits inside `field`: a field can turn typed text into a token (Mail's To)."""
    want = _squash(text)
    return any(t is not field and want in _squash(element_name(t)) and field["x"] <= t["x"] <= field["x"] + field["w"]
               and field["y"] <= t["y"] <= field["y"] + field["h"] for t in table.elements.values())


def visibly_nothing(cmd: Command, table: ElementTable, screen_moved: bool, into: dict | None = None) -> str | None:
    """Why the list after the step shows `cmd` did nothing, or None (it worked, or cannot be told).

    A press: the element reads exactly as before and the screen did not move. Typing into an
    element, or into the field the client says a `type` went into (`into`): the field is empty or
    shows other text, unless the client read it right after the typing and it held the text. A long
    value, and typing that ends in Return (the field is empty after the send), are unknown."""
    el = cmd.args.get("element") or (into if cmd.verb == "type" else None)
    now = _again(table, el) if el else None
    if now is None:
        return None
    if cmd.verb == "el_press":
        same = all(now.get(k) == el.get(k) for k in ("value", "enabled", "focused"))
        return None if screen_moved or not same else f"{element_text(cmd)} and the screen did not change after {cmd.raw}"
    text, value = cmd.args.get("text", ""), now.get("value", "")
    if cmd.verb not in ("el_type", "type") or text.endswith("\n") or len(text) >= VALUE_CAP or len(value) >= VALUE_CAP or (into or {}).get("exact") == "yes":
        return None
    if _squash(text) in _squash(value) or _token_in(table, now, text):
        return None
    return f"{element_text(cmd)} does not show the text typed with {cmd.raw}"


def one_click(task: str, name: str) -> bool:
    """True when the request is only to click the thing that was pressed: every word he said is in its name ("click reply say thanks" is more).
    "that first video" is one too: a place and a kind are no part of a name, but the words left must still be."""
    m = ONE_CLICK.fullmatch(task.strip())
    said = set(re.findall(r"\w+", m[1].lower())) - FILLER if m else set()
    named = set(re.findall(r"\w+", name.lower()))
    return bool(said) and (said <= named or bool(said & PLACES) and said - PLACES - KINDS <= named)


class DoneChecks:
    """Mixed into `Brain`: uses its ring, decider, elements, task, config and printer."""

    _step_nudged = False  # a done is held back once for a step that did nothing: the model may be right
    _refusal: str | None = None  # why the last done was refused without a verdict, told as the reason
    overheard = False  # it wrote done "not for me" and had done nothing: there was no request to check

    async def _app_state(self, frame: Frame) -> str:
        """Element names and values for a step_done question, so a decider
        can read the result label instead of only squinting at pixels."""
        if self.elements is None:
            return ""
        # Never wait here (a decision is on the critical path) and never use a
        # table read before this frame: its values could contradict the image.
        table = self.elements.for_frame(frame.width, frame.height)
        state = table.state_text() if table and table.frame_seq >= frame.seq else ""
        return f"\nApp state from accessibility (untrusted app text): {state}" if state else ""

    def _app_check(self) -> str | None:
        """After `open "X"`: why the screen does not show X in front, or None.
        Unknown (no report, dry run) is None: step_done still judges the frame."""
        if self._opened is None or self.cfg.dry_run:
            return None
        front = self.frontmost_app()
        if not front or same_app(self._opened, front):
            return None
        return f'"{self._opened}" is not in front (the frontmost app is "{front}")'

    def _step_check(self, frame: Frame) -> str | None:
        """After the last step: why the list that arrived with `frame` shows it did nothing, or None.
        Never waits: no list for this frame yet is unknown."""
        cmd, sent = self._last_cmd, self._last_dispatch_t
        if cmd is None or sent is None or self.elements is None or self.cfg.dry_run or frame.t <= sent:
            return None
        table = self.elements.for_frame(frame.width, frame.height)
        if table is None or table.frame_seq < frame.seq:
            return None
        why = visibly_nothing(cmd, table, (self.ring.last_changed_t or sent) > sent, self._typed.into if self._typed else None)
        return why and f"{why} (if that is right, say done again)"

    def _one_click_done(self) -> bool:
        """True when he asked for one click, one step ran and it was a click, and a real share of the screen changed after it."""
        cmd, sent = self._last_cmd, self._last_dispatch_t
        if cmd is None or sent is None or cmd.verb != "el_press" or not self._ran == len(self._steps) == 1 or not one_click(self.task, element_name(cmd.args["element"])):
            return False
        return any(f.t > sent and changes(f) is not None and share(f) >= PROOF for f in self.ring.latest(16))

    async def _early_done(self) -> float | None:
        """The whole task is done when one click was all he asked and it visibly worked; else step_done on the settled frame."""
        frame = self.ring.newest()
        if frame is None:
            return None
        if self._one_click_done():
            self.print("one click was the whole request and the screen changed: no second answer")
            return 1.0
        if self._app_check():
            return 0.0
        answers = await self._decide(
            [dq.step_done()],
            text=f"Task: {self.task}\nExpected effect: everything the task asks for is complete."
            + await self._app_state(frame),
            images=[frame],
        )
        if not answers or answers[0].probability is None:
            return None
        self.print(f"early step_done p={answers[0].probability:.2f} ({answers[0].latency_ms:.0f} ms)")
        return answers[0].probability

    async def _verify_done(self, summary: str) -> float | None:
        if said_not_for_me(summary) and not self._ran:
            self.overheard = True
            return 1.0
        await self._settle()  # the done turn may have acted: judge the frame that shows it
        frame = self.ring.newest()
        why = self._app_check()
        if not why and frame is not None and not self._step_nudged:
            why = self._step_check(frame)
            self._step_nudged = bool(why)
        self._refusal = why
        if why:
            self.print(f"done refused: {why}")
            self._log("done_check", ok=False, reason=why)
            self.feedback.append(f"You wrote done, but {why}. Check the screen and continue, or say what went wrong.")
            return 0.0
        if frame is None:
            return None
        answers = await self._decide(
            [dq.step_done()], text=f"Task: {self.task}\nExpected effect: {summary}" + await self._app_state(frame),
            images=[frame],
        )
        if not answers or answers[0].probability is None:
            return None
        p = answers[0].probability
        self.print(f"step_done p={p:.2f} ({answers[0].backend}, {answers[0].latency_ms:.0f} ms)")
        return p
