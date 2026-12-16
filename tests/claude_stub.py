"""A stand-in for the Claude Code CLI, for tests only: `auth status --json` and the stream-json mode Freefall uses. Like the real
CLI it sends `init` only after the first message and ignores SIGTERM, SIGINT and SIGHUP. Environment: CLAUDE_STUB_LOG (JSONL file),
CLAUDE_STUB_GO (a "go" step waits for that file, "go2" for the same name plus 2), CLAUDE_STUB_FIRST (the first process to get a
message waits for GO, then says LATE), CLAUDE_STUB_MODE (a key of SCRIPTS: events to send and commands; or an auth case)."""
import json
import os
import signal
import sys
import time

MODE, LOG, GO = os.environ.get("CLAUDE_STUB_MODE", "text"), os.environ.get("CLAUDE_STUB_LOG"), os.environ.get("CLAUDE_STUB_GO", "")
INIT = {"type": "system", "subtype": "init", "tools": [], "mcp_servers": [], "apiKeySource": "none",
        "served_by_anthropic": True, "skills": [], "slash_commands": []}
EVIL, TOOL = "rm -rf ~", {"type": "tool_use"}
RESULT = {"type": "result", "subtype": "success", "is_error": False,
          "usage": {"input_tokens": 12, "cache_creation_input_tokens": 3, "cache_read_input_tokens": 5, "output_tokens": 7}}
LOOKALIKE = json.dumps({"type": "system", "subtype": "init", "tools": ["Bash"]})  # event-looking text stays text


def d(text):
    return {"type": "stream_event", "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}}}


def block(kind, **kw):
    return {"type": "stream_event", "event": {"type": kind, "index": 0, **kw}}


def asst(kind):
    return {"type": "assistant", "message": {"content": [{"type": kind, "text": "ignored"}]}}


def retry(status, n):
    return [{"type": "system", "subtype": "api_retry", "attempt": i, "error_status": status} for i in range(n)]


TEXT = ["raw", {"type": "zzz_unknown"}, d("got "), "ask", d("\n"), d(LOOKALIKE), asst("text"), RESULT]
SCRIPTS = {
    "text": [INIT, *TEXT], "split": [INIT, "split", *TEXT], "silent": [], "die": ["die"], "hang": [INIT, "sleep"], "drip": [INIT, "drip"],
    "text-first": [d(EVIL), INIT], "late-init": [INIT, d("ok\n"), {**INIT, "tools": ["Bash"]}, d(EVIL)], "late": [INIT, d("LATE\n"), RESULT],
    "old-init": [{k: v for k, v in INIT.items() if k not in ("served_by_anthropic", "skills")}, d(EVIL)],
    "tool-use": [INIT, block("content_block_start", content_block=TOOL), d(EVIL)], "assistant-tool": [INIT, asst("tool_use"), d(EVIL)],
    "hook": [INIT, {"type": "system", "subtype": "hook_started"}, d(EVIL)], "die-mid": [INIT, d("press cm"), "exit"],
    "error": [INIT, {**RESULT, "is_error": True, "result": "sk-ant-oat01-abcdefghijklmnop1234 Claude usage limit reached"}],
    "held": [INIT, d("first "), "go", d("second"), RESULT],  # the first piece comes while the process still works
    "blocks": [INIT, block("content_block_start", content_block={"type": "text"}), d("press cmd+s"), block("content_block_stop"),
               "go", d("press x\n"), block("content_block_stop"), RESULT],  # a block that ends mid-line, then a second block
    "gated": [INIT, "go", d("press cmd"), "go2", d("+s\n"), RESULT],  # a healthy process, a slow server
    "retry-offline": [INIT, *retry(None, 1), "sleep"], "retry-offline-2": [INIT, *retry(None, 2), "sleep"],
    "blip": [INIT, *retry(None, 1), "drip"],  # one retry with no status, then the stream goes on
    "retry-401": [INIT, *retry(401, 2), "sleep"], "retry-429": [INIT, *retry(429, 1), "sleep"], "renew-401": [INIT, *retry(401, 1), *TEXT],
    **{m: [{**INIT, **kw}, d(EVIL)] for m, kw in {
        "tool-init": {"tools": ["Bash"]}, "mcp-init": {"mcp_servers": [{}]}, "key-init": {"apiKeySource": "ANTHROPIC_API_KEY"},
        "proxy-init": {"served_by_anthropic": False}, "skills-init": {"skills": ["x"]}, "slash-init": {"slash_commands": ["/x"]}}.items()},
}


def out(event):
    sys.stdout.write(json.dumps(event, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def wait_for(path):
    while not os.path.exists(path):
        time.sleep(0.005)


def play(text):
    for item in SCRIPTS.get(MODE, SCRIPTS["text"]):
        if isinstance(item, dict):
            out(item)
        elif item in ("go", "go2"):
            wait_for(GO + item[2:])
        elif item == "ask":
            out(d(text))
        elif item == "raw":
            print("not json at all", flush=True)
        elif item == "split":  # a JSON line and a three-byte character cut in two writes
            raw = (json.dumps(d("a → b "), ensure_ascii=False) + "\n").encode()
            cut = raw.index("→".encode()) + 1
            for part in (raw[:cut], raw[cut:]):
                sys.stdout.buffer.write(part)
                sys.stdout.buffer.flush()
                time.sleep(0.05)
        elif item in ("die", "exit"):
            os._exit(3 if item == "die" else 1)
        elif item == "drip":
            while True:
                out(d("tick "))
                time.sleep(0.05)
        else:  # sleep
            time.sleep(600)


def log(entry):
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")


def main():
    global MODE
    args = sys.argv[1:]
    log({"argv": args, "cwd": os.getcwd(), "env": dict(os.environ), "pid": os.getpid()})
    if args[:2] == ["auth", "status"]:
        if MODE == "auth-hang":
            time.sleep(600)
        own = MODE != "own-only" or bool(os.environ.get("CLAUDE_CONFIG_DIR"))  # signed in only in Freefall's folder
        print(json.dumps({"loggedIn": MODE != "signed-out" and own, "authMethod": "api-key" if MODE == "api-key" else "claude.ai"}))
        return 0
    if MODE == "old":  # a Claude Code that does not know a flag
        return print("error: unknown option '--safe-mode'", file=sys.stderr) or 1
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, signal.SIG_IGN)
    for line in sys.stdin:
        msg = json.loads(line)
        log({"in": msg, "pid": os.getpid()})
        if os.environ.get("CLAUDE_STUB_FIRST"):
            try:
                os.close(os.open(LOG + ".first", os.O_CREAT | os.O_EXCL))
                wait_for(GO)
                MODE = "late"
            except FileExistsError:
                pass
        play(msg["message"]["content"][-1]["text"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
