"""freefall run | doctor | replay | bench"""
from __future__ import annotations

import argparse
import asyncio
import errno
import os
import sys
import time
from pathlib import Path

from . import __version__
from .config import Config, ConfigError, load_config, split_spec
from .issues_cli import register as register_issues


# --------------------------------------------------------------------- helpers
def _config_from_args(args) -> Config:
    overrides = {
        "provider": getattr(args, "provider", None),
        "decider": getattr(args, "decider", None),
        "max_turns": getattr(args, "max_turns", None),
        "fps": getattr(args, "fps", None),
        "display": getattr(args, "display", None),
        "runs_dir": getattr(args, "runs_dir", None),
        "pointer": getattr(args, "pointer", None),
    }
    cfg = load_config(getattr(args, "config", None), overrides)
    if getattr(args, "exclude_app", None):
        cfg.exclude_bundle_ids = list(cfg.exclude_bundle_ids) + list(args.exclude_app)
    return cfg


# ---------------------------------------------------------------------- doctor
def _perm_checks_windows() -> list[tuple[str, str, str]]:
    """Windows has no TCC-style permission prompts; report what applies."""
    rows = []
    try:
        import ctypes

        elevated = bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        elevated = False
    rows.append(("Screen capture", "ok", "capture (no permission prompt on Windows)"))
    rows.append(
        (
            "Input injection",
            "ok" if elevated else "limited",
            "--live" + ("" if elevated else " (elevated targets need running as administrator)"),
        )
    )
    return rows


def _perm_checks_macos() -> list[tuple[str, str, str]]:
    rows = []
    try:
        import Quartz as Q

        rows.append(("Screen Recording", "ok" if Q.CGPreflightScreenCaptureAccess() else "MISSING", "capture"))
        rows.append(("Input Monitoring", "ok" if Q.CGPreflightListenEventAccess() else "MISSING", "user-input interrupt, Esc x2"))
        rows.append(("Post events", "ok" if Q.CGPreflightPostEventAccess() else "MISSING", "--live injection"))
    except Exception as exc:
        rows.append(("Quartz", f"ERROR {exc}", ""))
    from .act.ax import is_trusted

    rows.append(("Accessibility", "ok" if is_trusted() else "MISSING", "AX inspect, --live injection"))
    return rows


def _perm_checks() -> list[tuple[str, str, str]]:
    if sys.platform == "win32":
        return _perm_checks_windows()
    return _perm_checks_macos()


async def _ping(spec: str, cfg: Config) -> str:
    from .providers import get_provider
    from .providers.base import Message

    try:
        p = get_provider(spec, cfg)
        t0 = time.perf_counter()
        first = None
        text = ""
        async for chunk in p.stream([Message("user", "Reply with the single word: ok")], max_tokens=20):
            if first is None:
                first = (time.perf_counter() - t0) * 1000
            text += chunk
        total = (time.perf_counter() - t0) * 1000
        return f"ok  first token {first or 0:.0f} ms, total {total:.0f} ms, reply {text.strip()[:20]!r}"
    except Exception as exc:
        return f"FAIL {type(exc).__name__}: {str(exc)[:160]}"


PERM_PANES = {
    "Screen Recording": ("Privacy_ScreenCapture", "Screen & System Audio Recording",
                         "Freefall cannot see the screen, so the model gets no frames."),
    "Accessibility": ("Privacy_Accessibility", "Accessibility",
                      "Freefall cannot press buttons or type in live mode."),
    "Input Monitoring": ("Privacy_ListenEvent", "Input Monitoring",
                         "Esc twice (the stop key) and stop-on-touch do not work."),
    "Post events": ("Privacy_Accessibility", "Accessibility",
                    "live mode cannot post clicks or keys."),
}


def _host_app() -> str:
    """Plain name of the app that owns this terminal's permissions."""
    term = os.environ.get("TERM_PROGRAM", "")
    return {"Apple_Terminal": "Terminal", "iTerm.app": "iTerm", "vscode": "Visual Studio Code (or Cursor)",
            "WezTerm": "WezTerm", "ghostty": "Ghostty", "WarpTerminal": "Warp"}.get(term, term or "your terminal app")


def doctor_fixes(perms: list[tuple[str, str, str]], host_app: str = "your terminal app") -> list[str]:
    """Plain-word fixes for the permissions `doctor` found missing. Empty list = nothing to fix."""
    fixes: list[str] = []
    for name, status, _why in perms:
        if status == "ok" or name not in PERM_PANES:
            continue
        pane, label, effect = PERM_PANES[name]
        fixes.append(f"{name} is off, so {effect} Open System Settings > Privacy & Security > {label}, turn on "
                     f"{host_app}, then quit and reopen it. Shortcut: "
                     f"open 'x-apple.systempreferences:com.apple.preference.security?{pane}'")
    return fixes


def pointer_check(cfg: Config, probe=None) -> tuple[str, str | None]:
    """(status line, fix or None) for the pointer lane. Sends no frames."""
    if not cfg.pointer or cfg.pointer.strip().lower() in ("off", "none"):
        return "off (optional: FREEFALL_POINTER=dexter and FREEFALL_DEXTER_URL=ws://host:port/ws)", None
    from .point import PointerError, pointer_url
    from .point.dexter import cleartext_remote
    from .point.dexter import probe as dexter_probe

    try:
        url = pointer_url(cfg.pointer, cfg)
    except PointerError as exc:
        return f"MISCONFIGURED: {exc}", f"The pointer lane is on but {exc}."
    try:
        status = asyncio.run((probe or dexter_probe)(url, cfg.api_key("dexter")))
    except PointerError as exc:
        return f"NOT REACHABLE: {exc}", (
            f"The pointer lane is on but no dexter-server answers at {url}. Start one (on a Mac: "
            "dexter-server serve --host 127.0.0.1 --port 8770 --device mlx), fix FREEFALL_DEXTER_URL, "
            "or unset FREEFALL_POINTER.")
    line = f"{url} ok, {status}"
    if cleartext_remote(url):
        line += " (WARNING: ws:// to another host sends app frames unencrypted; use wss:// or an SSH tunnel)"
    return line + ". Frames flow only from a client with a target app.", None


def claude_plan_check(cfg: Config, find=None, status=None, own=None) -> tuple[str, str | None]:
    """(status line, fix or None) for "Use my Claude plan". Runs only
    `claude auth status --json`; reports its category and whose sign-in it is, never an email, token or output."""
    from .providers import claude_plan

    if None in (find, status, own):
        from .providers import claude_cli

        find, status, own = find or claude_cli.find_claude, status or claude_cli.login_status, own or claude_cli.config_dir
    claude = find(cfg)
    selected = split_spec(cfg.provider)[0] != "fake"  # any other spec runs on the Claude plan
    if not claude:
        return ("Claude CLI not found" + (" (Freefall needs it: it runs on your Claude plan)" if selected else ""),
                claude_plan.INSTALL_HINT if selected else None)
    try:
        folder = own()
    except claude_plan.ProviderError as exc:
        return f"Claude CLI at {claude}, Freefall's sign-in folder is not safe to use", str(exc)
    state = status(claude, folder) if folder else status(claude)
    words = {"claude": "signed in with your Claude plan", "api-key": "signed in with an API key (not a Claude plan)",
             "signed-out": "not signed in", "unknown": "sign-in state unknown"}[state]
    which = "Freefall's own sign-in" if folder else "this Mac's sign-in"
    line = f"Claude CLI at {claude}, {words} ({which})" + ("; selected" if selected else "; use it with --provider claude-plan:")
    fix = f"The Claude plan is selected but the Claude CLI is {words}. {claude_plan.SIGN_IN_HINT}" if selected and state != "claude" else None
    return line, fix


def _port_open(host: str, port: int) -> bool:
    import socket

    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex((host, port)) == 0


def cmd_doctor(args) -> int:
    cfg = _config_from_args(args)
    print(f"freefall {__version__} doctor\n")
    print("Permissions (granted to the app that runs this terminal):")
    perms = _perm_checks()
    for name, status, why in perms:
        print(f"  {name:<17} {status:<14} {why}")
    try:
        from .capture.displays import cursor_position, list_displays

        print("\nDisplays:")
        unit = "px" if sys.platform == "win32" else "pt"
        for d in list_displays():
            main = " main" if d.is_main else ""
            print(f"  id {d.display_id}{main}: origin ({d.x:.0f},{d.y:.0f}) {d.width_pt:.0f}x{d.height_pt:.0f} {unit} @{d.scale:g}x")
        cx, cy = cursor_position()
        print(f"  cursor at ({cx:.0f},{cy:.0f})")
    except Exception as exc:
        print(f"\nDisplays: error {exc}")
    from .providers import VENDORS  # an old spec runs on the Claude plan, so say that
    print(f"\nConfigured: provider={cfg.provider if split_spec(cfg.provider)[0] in VENDORS else 'claude-plan:'} decider={cfg.decider}")
    brain_up = _port_open("127.0.0.1", 8765)
    how = "start with freefall serve" if sys.platform == "win32" else "Freefall.app starts one by itself; by hand: freefall serve"
    print("Brain on 127.0.0.1:8765: " + ("running" if brain_up else f"not running ({how})"))
    if args.ping:
        print("\nPing (tiny text request on your Claude plan):")
        for spec in args.ping_spec or [cfg.provider]:
            print(f"  {spec:<40} {asyncio.run(_ping(spec, cfg))}")
    point_line, point_fix = pointer_check(cfg)
    print(f"Pointer lane: {point_line}")
    claude_line, claude_fix = claude_plan_check(cfg)
    print(f"Claude plan: {claude_line}")
    fixes = doctor_fixes(perms, _host_app())
    fixes += filter(None, (point_fix, claude_fix))
    if not fixes:
        print("\nAll good. Try a safe dry run: freefall run --text \"open the Downloads folder\"")
    else:
        print(f"\nTo fix ({len(fixes)}):")
        for i, fix in enumerate(fixes, 1):
            print(f"  {i}. {fix}")
    return 0


# ------------------------------------------------------------------------- run
async def _run_async(args, cfg: Config) -> int:
    from .act.backend import make_input_backend
    from .act.executor import Executor
    from .brain import Brain, BrainConfig, Printer, timing_table
    from .capture.backends import make_backend
    from .capture.capturer import Capturer
    from .capture.displays import cursor_position, pick_display
    from .capture.gate import ChangeGate
    from .capture.ring import FrameRing
    from .clock import SessionClock
    from .decide import get_decider
    from .providers import get_provider
    from .safety import KillSwitch, SafetyGate, terminal_confirm
    from .tasks import TaskStore
    from .telemetry import Telemetry

    live = bool(args.live)
    clock = SessionClock()
    out = Printer(clock)
    tele = Telemetry(cfg.runs_dir, clock)
    out(f"freefall {__version__} | mode={'LIVE' if live else 'dry-run (nothing is injected)'} | session {tele.session_id}")

    provider = get_provider(cfg.provider, cfg)
    decider = get_decider(cfg.decider, cfg)
    out(f"provider={provider.name} decider={decider.name}")
    tele.event("session", version=__version__, live=live, provider=provider.name, decider=decider.name,
               config={k: v for k, v in cfg.public_dict().items() if k != "key_envs"})

    try:
        display = pick_display(cfg.display)
        backend = make_backend(args.capture_backend, cfg.exclude_bundle_ids)
    except Exception as exc:
        out(f"capture unavailable: {exc}")
        tele.close()
        return 2
    ring = FrameRing(cfg.ring_size)
    capturer = Capturer(
        backend, display, clock, ring, fps=cfg.fps, max_edge=cfg.max_edge, jpeg_quality=cfg.jpeg_quality,
        gate=ChangeGate(cfg.change_threshold, cfg.heartbeat_s),
    )
    unit = "px" if sys.platform == "win32" else "pt"
    out(f"capture: {backend.name} display {display.display_id} {display.width_pt:.0f}x{display.height_pt:.0f} {unit} "
        f"@{display.scale:g}x, <= {cfg.max_edge} px, {cfg.fps:g} fps max, change-gated")
    capturer.start()

    killswitch = KillSwitch()
    exec_backend = make_input_backend(live)
    executor = Executor(exec_backend, clock, killswitch, live=live)
    gate = SafetyGate(decider, threshold=cfg.risk_threshold, timeout_s=cfg.risk_timeout_s, mode=cfg.risk_check,
                      confirm=terminal_confirm, live=live,
                      confirmations=cfg.confirmations and not getattr(args, "no_confirm", False))
    tasks = TaskStore(Path(cfg.data_dir) / "tasks.sqlite", session=tele.session_id)
    from .act.ax import element_chain

    brain = Brain(
        provider=provider, decider=decider, ring=ring, executor=executor, gate=gate, clock=clock,
        telemetry=tele, tasks=tasks, killswitch=killswitch, printer=out, cursor=cursor_position,
        ax_chain=None if sys.platform == "win32" else element_chain,
        config=BrainConfig(max_turns=cfg.max_turns, max_seconds=cfg.max_seconds, max_tokens=cfg.max_tokens,
                           frames_per_turn=cfg.frames_per_turn, app_response_timeout_s=cfg.app_response_timeout_s,
                           coordinate_space=cfg.coordinate_space,
                           dry_run=not live, show_events=not args.quiet),
    )

    monitor = None
    if not args.no_tap:
        from .act.interrupt import UserInputMonitor

        loop = asyncio.get_running_loop()
        monitor = UserInputMonitor(
            killswitch,
            on_user_input=(lambda kind: loop.call_soon_threadsafe(brain.interrupt, f"user {kind}")) if live else None,
            on_kill=lambda: loop.call_soon_threadsafe(out, "KILL SWITCH: Esc x2, stopping"),
        ).start()
        brain.user_idle = monitor.idle_for
        if monitor.error:
            out(f"warning: {monitor.error}; Esc x2 and user-input interruption are OFF")
            if live:
                out("refusing --live without the input monitor")
                monitor.stop()
                tasks.close()
                tele.close()
                capturer.stop()
                return 2
        else:
            out("input tap on: Esc twice within 1 s stops everything" + ("; your input pauses the agent" if live else ""))

    task_text = args.text
    try:
        if not task_text:
            out("nothing to do: pass --text")
            return 2
        out(f"task: {task_text}")
        result = await brain.run(task_text)
    except KeyboardInterrupt:
        killswitch.trigger("Ctrl+C")
        raise
    finally:
        executor.release_all()
        capturer.stop()
        if monitor:
            monitor.stop()

    if result.status == "unverified":
        out(f"result: unverified after {result.turns} turn(s), {result.commands} command(s); "
            f"model claimed: {result.summary}")
        out(f"  why: {result.error}")
    else:
        out(f"result: {result.status} after {result.turns} turn(s), {result.commands} command(s)"
            + (f": {result.summary}" if result.summary else "") + (f" [{result.error}]" if result.error else ""))
    print("\nPer-action clocks (ms): obs=observation net=transport inf=inference line=writing the line "
          "disp=dispatch app=app response fb=feedback")
    print(timing_table(result.timings))
    cs = capturer.stats
    print(f"\ncapture: {cs['grabs']} grabs, {cs['kept']} kept by change gate, last grab {cs['grab_ms']} ms, "
          f"encode {cs['encode_ms']} ms" + (f", errors {cs['errors']} ({capturer.last_error})" if cs["errors"] else ""))
    print(f"log: {tele.path}")
    tele.close()
    tasks.close()
    ok = {"done", "asked", "max_turns"} | ({"unverified"} if not live else set())  # dry-run cannot verify
    return 0 if result.status in ok else 1


def cmd_run(args) -> int:
    cfg = _config_from_args(args)
    if args.live:
        if split_spec(cfg.provider)[0] == "fake":
            print(f"refusing --live: {cfg.provider} is a scripted model that does not look at the screen, "
                  "so it runs in dry-run only. Pick a real model for --live.")
            return 2
        if sys.platform == "win32" and args.no_tap:
            print("Windows live input requires the Esc and user-input hooks. Remove --no-tap.")
            return 2
        cfg.dry_run = False
        if not args.yes_live:
            print("LIVE mode moves your mouse and types on this computer. Esc twice stops it.")
            try:
                answer = input("Type 'live' to continue: ")
            except EOFError:
                print("aborted: no terminal to type the confirmation in; use --yes-live to skip it")
                return 2
            if answer.strip() != "live":
                print("aborted")
                return 2
    try:
        return asyncio.run(_run_async(args, cfg))
    except KeyboardInterrupt:
        print("\nstopped (Ctrl+C); held keys released")
        return 130


# ---------------------------------------------------------------------- replay
def cmd_replay(args) -> int:
    from .brain import timing_table
    from .clock import ActionTiming
    from .telemetry import RunRecordError, iter_run

    path = Path(args.run)
    if path.is_dir():
        latest = max(
            (entry for entry in path.glob("*.jsonl") if entry.is_file()),
            key=lambda entry: (entry.stat().st_mtime_ns, entry.name),
            default=None,
        )
        if latest is None:
            print(f"no runs in {path}")
            return 1
        path = latest
    events = []
    incomplete = False
    try:
        for event in iter_run(path):
            events.append(event)
    except RunRecordError as exc:
        if not exc.unterminated or not events:
            print(f"cannot replay {path}: {exc}", file=sys.stderr)
            return 1
        incomplete = True
        print(
            f"warning: {path}: {exc} at the end of the log; showing complete records only",
            file=sys.stderr,
        )
    except OSError as exc:
        print(f"cannot replay {path}: {exc.strerror}", file=sys.stderr)
        return 1
    timings = []
    print(f"replay {path}")
    for ev in events:
        kind = ev["type"]
        if kind == "session":
            print(f"session: provider={ev.get('provider')} decider={ev.get('decider')} live={ev.get('live')}")
        elif kind == "turn":
            print(f"[{ev['t']:7.3f}] turn {ev['turn']} frame #{ev['frame_seq']}")
        elif kind == "turn_done":
            for line in (ev.get("text") or "").splitlines():
                if line.strip():
                    print(f"           | {line}")
        elif kind == "timing":
            fields = {k: ev.get(k) for k in ActionTiming.__dataclass_fields__}
            timings.append(ActionTiming(**fields))
        elif kind == "run_done":
            print(f"[{ev['t']:7.3f}] {ev['status']}: {ev.get('summary', '')}")
    if timings:
        print()
        print(timing_table(timings))
    return 1 if incomplete else 0


# ----------------------------------------------------------------------- bench
def cmd_bench(args) -> int:
    from .capture.backends import make_backend
    from .capture.displays import pick_display
    from .capture.gate import encode_jpeg

    cfg = _config_from_args(args)
    try:
        display = pick_display(cfg.display)
        backend = make_backend(args.capture_backend, cfg.exclude_bundle_ids)
    except Exception as exc:
        print(f"capture unavailable: {exc}", file=sys.stderr)
        return 2
    grabs, encs, sizes = [], [], []
    for _ in range(args.n):
        t0 = time.perf_counter()
        img = backend.grab(display, cfg.max_edge)
        t1 = time.perf_counter()
        jpeg = encode_jpeg(img, cfg.jpeg_quality)
        t2 = time.perf_counter()
        grabs.append((t1 - t0) * 1000)
        encs.append((t2 - t1) * 1000)
        sizes.append(len(jpeg))
    med = lambda xs: sorted(xs)[len(xs) // 2]  # noqa: E731
    print(f"capture {backend.name}: {img.width}x{img.height}, grab median {med(grabs):.1f} ms, "
          f"jpeg q{cfg.jpeg_quality} median {med(encs):.1f} ms, {med(sizes) // 1024} KB")
    if args.provider:
        for _ in range(args.provider_n):
            print(f"{args.provider}: {asyncio.run(_ping(args.provider, cfg))}")
    return 0


# ------------------------------------------------------------------------ main
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="freefall", description="Voice-and-screen computer-use agent for macOS and Windows")
    p.add_argument("--version", action="version", version=f"freefall {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--config", help="TOML config path")
        sp.add_argument("--display", type=int, help="0 = display under cursor (default), N = Nth display")
        sp.add_argument("--exclude-app", action="append", metavar="BUNDLE_ID", help="hide an app from capture (macOS only)")
        sp.add_argument("--capture-backend", default="auto", choices=["auto", "sck", "mss"])

    r = sub.add_parser("run", help="run the agent loop")
    common(r)
    r.add_argument("--provider", help="claude-plan[:model] (default) or fake:demo")
    r.add_argument("--decider", help="local (default)")
    r.add_argument("--text", help="task text")
    mode = r.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", default=True, help="print commands, inject nothing (default)")
    mode.add_argument("--live", action="store_true", help="inject real input")
    r.add_argument("--yes-live", action="store_true", help="skip the interactive live-mode confirmation")
    r.add_argument("--max-turns", type=int)
    r.add_argument("--fps", type=float)
    r.add_argument("--runs-dir")
    r.add_argument("--no-tap", action="store_true", help="disable the input monitor (dry-run only on Windows)")
    r.add_argument("--no-confirm", action="store_true",
                   help="never ask before sending, deleting, paying or entering credentials")
    r.add_argument("--quiet", action="store_true", help="hide mapped OS events")
    r.set_defaults(func=cmd_run)
    d = sub.add_parser("doctor", help="check permissions and your Claude plan")
    common(d)
    d.add_argument("--ping", action="store_true", help="send a tiny request to the selected model")
    d.add_argument("--ping-spec", action="append", help="provider spec to ping (repeatable)")
    d.set_defaults(func=cmd_doctor)
    rp = sub.add_parser("replay", help="print a recorded run (JSONL) with its timing table")
    rp.add_argument("run", nargs="?", default="runs", help="run file or runs/ directory (latest)")
    rp.set_defaults(func=cmd_replay)
    register_issues(sub)
    b = sub.add_parser("bench", help="measure capture and provider latency")
    common(b)
    b.add_argument("-n", type=int, default=10)
    b.add_argument("--provider", help="also ping this provider")
    b.add_argument("--provider-n", type=int, default=3)
    b.set_defaults(func=cmd_bench)
    serve = sub.add_parser("serve", help="listen for v1 app sessions")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    for key in ("provider", "decider", "config"):
        serve.add_argument("--" + key)
    serve.add_argument("--runs-dir", help="write a JSONL timing log per app session here (local only)")
    serve.add_argument("--pointer", help="pointer lane for `point` lines: dexter or dexter:ws://host:port/ws")
    serve.set_defaults(func=cmd_serve)
    mcp = sub.add_parser("mcp", help="expose local brain tools over stdio or HTTP")
    mcp.add_argument("--http", metavar="127.0.0.1:8766")
    mcp.set_defaults(func=cmd_mcp)
    return p


def exit_with_app(stdin=None) -> None:
    """Freefall.app keeps our stdin open; when the app goes away (even a crash
    or force quit) stdin closes and the brain it started exits with it, so a
    stale brain with old keys never outlives the app."""
    import signal
    import threading

    stream = stdin or sys.stdin.buffer

    def watch():
        try:
            while stream.read(4096):
                pass
        except (OSError, ValueError):
            pass
        os.kill(os.getpid(), signal.SIGTERM)

    threading.Thread(target=watch, name="exit-with-app", daemon=True).start()


def cmd_serve(args):
    from .server import serve

    cfg = _config_from_args(args)
    if getattr(args, "runs_dir", None):
        cfg.log_sessions = True
    if os.environ.get("FREEFALL_EXIT_WITH_APP") == "1":
        exit_with_app()
    if cfg.pointer and cfg.pointer.strip().lower() not in ("off", "none"):
        from .point import PointerError, pointer_url

        try:
            print(f"pointer lane: {cfg.pointer} at {pointer_url(cfg.pointer, cfg)} "
                  "(used only by clients with a target app)", flush=True)
        except PointerError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    print(f"brain listening on ws://{args.host}:{args.port}/v1/session "
          f"(provider={cfg.provider} decider={cfg.decider})", flush=True)
    try:
        asyncio.run(serve(args.host, args.port, cfg))
    except OSError as exc:
        # 48 on macOS, 98 on Linux; Windows sockets report WSAEADDRINUSE (10048).
        if exc.errno in (errno.EADDRINUSE, getattr(errno, "WSAEADDRINUSE", None)):
            check = f"netstat -ano | findstr :{args.port}" if sys.platform == "win32" else f"lsof -i :{args.port}"
            print(f"error: port {args.port} is already in use. Another brain may be running "
                  f"(check with: {check}), or pass --port.", file=sys.stderr)
            return 2
        raise
    except KeyboardInterrupt:
        return 0


def cmd_mcp(args):
    from .mcp import run
    run(args.http)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
