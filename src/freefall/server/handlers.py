"""What the brain does with each event the client sends: one handler per event name."""

import math

from ..brain.app_hints import app_hints
from . import listen, side

NO_EARS = "Freefall can't hear you. Turn on Dictation and allow Speech Recognition for Freefall in System Settings."


def _point(value):
    """A client-sent {x, y} in global points, or None."""
    if not isinstance(value, dict):
        return None
    x, y = value.get("x"), value.get("y")
    if type(x) not in (int, float) or type(y) not in (int, float) or not (math.isfinite(x) and math.isfinite(y)):
        return None
    return {"x": float(x), "y": float(y)}


async def on_media_frame_meta(s, d, kind):
    if type(d["seq"]) is not int or ("display" in d and (
        type(d["display"]) is not int or not 0 <= d["display"] <= 0xFFFFFFFF
    )):
        raise ValueError("invalid frame metadata")
    for f in s.ring.latest(s.cfg.ring_size):
        if f.seq == d["seq"]:
            f.meta.update(
                {
                    k: d[k]
                    for k in ("display", "scale", "changed_rect", "changed_rects", "region", "windows")
                    if k in d
                }
            )
            s.telemetry and s.telemetry.frame(f)  # the problem list learns how much of the screen each step changed


async def on_input_audio_end(s, d, kind):
    await s.emit("error", code="audio_removed", message=NO_EARS)


async def on_input_speech(s, d, kind):
    s.request_pointer = _point(d.get("pointer"))
    s.resume.talk()  # a pause waits for his words
    asked = await s.asked(d) if d.get("final") is True else ()
    await s.ears.hear(d.get("utterance"), d.get("text"), d.get("final"), asked)


async def on_ax_menu(s, d, kind):
    s.menu_app, s.menu = listen.menu_items(d)
    listen.warm(s.cfg)  # turning Freefall on always sends the menu


async def on_input_text_append(s, d, kind):
    s.request_pointer = _point(d.get("pointer"))
    await s.ears.typed(d["text"], await s.asked(d))


async def on_client_state(s, d, kind):
    held = d.get("held", [])
    if not isinstance(held, list) or not all(isinstance(k, str) for k in held):
        raise ValueError("invalid held keys")
    if "displays" in d:
        s.set_displays(d["displays"])
    s.state.update({k: v for k, v in d.items() if k != "displays"})
    if "drive_consent" in d:
        s.consent = d["drive_consent"] is True
        if not s.consent and s.mode == "drive":
            await s.stop()
            s.mode = "dry-run"


async def on_computer_command_results(s, d, kind):
    for r in d["results"]:
        if r["cmd_id"] == getattr(s, "cmd_id", None) or str(r["cmd_id"]).startswith(side.PREFIX):
            s.resolve(r["cmd_id"], r)


async def on_confirm_reply(s, d, kind):
    # Confirms and commands wait in the same table: a reply carrying the running command's id must not resolve it as done.
    if d["confirm_id"] != getattr(s, "cmd_id", None):
        s.resolve(d["confirm_id"], d["approved"] is True or (d.get("reason") == "not_shown" and "not_shown"))  # a no, with why


async def on_computer_input_nack(s, d, kind):
    scope = d.get("scope")
    if scope not in ("user-input", "bump") or not await s.resume.nudge(scope == "bump"):  # a touch only pauses
        await s.stop()


async def on_ax_result(s, d, kind):
    s.resolve(d["query_id"], d)


async def on_ax_elements(s, d, kind):
    # From a client bound to one target app, or a whole-screen client
    # that names the front app its table holds (PROTOCOL.md).
    app = listen.app_name(d.get("app"))
    unchanged = d.get("unchanged") is True  # keeps the last table, so it needs no name
    if s.local or not (s.target_app or app or unchanged):
        raise ValueError("element tables need a client with a target app or the front app's name")
    s.elements.receive(d)
    if app:
        s.front = s.state["frontmost_app"] = app
        s.telemetry and s.telemetry.front(app)
    if app and not unchanged:
        bundle, title = d.get("bundle"), d.get("title")
        s.recent.window = title if isinstance(title, str) else None
        s.front_hints = app_hints(app, bundle if isinstance(bundle, str) else None,
                                  title if isinstance(title, str) else None)


async def on_task(s, d, kind):
    key = int(d["task_id"])
    if not s.tasks.get(key):
        raise ValueError("unknown task")
    if s.current == key or (
        kind == "task.activate"
        and s.job
        and not s.job.done()
    ):
        await s.stop()
    if kind == "task.activate":
        await s.start(s.tasks.get(key).title, key=key)
    else:
        s.tasks.done(key)
        if kind == "task.dismiss":
            s.stopped.add(key)
        else:
            s.stopped.discard(key)
        await s.publish_tasks()


HANDLERS = {
    "media.frame.meta": on_media_frame_meta,
    "input.audio.end": on_input_audio_end,
    "input.speech": on_input_speech,
    "ax.menu": on_ax_menu,
    "input.text.append": on_input_text_append,
    "client.state": on_client_state,
    "computer.command.results": on_computer_command_results,
    "confirm.reply": on_confirm_reply,
    "computer.input.nack": on_computer_input_nack,
    "ax.result": on_ax_result,
    "ax.elements": on_ax_elements,
    "task.activate": on_task,
    "task.dismiss": on_task,
    "task.finish": on_task,
}
