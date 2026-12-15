"""The Mac's side of the wire, and a real brain to talk to, for the instant-feel tests.

`running_brain` starts `freefall.server.serve` on a free port with HOME in a
temporary folder. `InstantClient` sends frames, element tables, menus and
speech as the contracts (R1.md C3 to C5) say, and acknowledges commands.
`StubClaude` is the model: a set delay, and it counts how often it is asked. Nothing here can reach
his real Freefall: HOME and the data folder are temporary, and the real `claude` cannot be found or started.
Everything is timed on one clock, `time.perf_counter()`, from the moment the
client sends to the moment it receives.
"""

import asyncio
import json
import os
import socket
import struct
import sys
import time
from contextlib import asynccontextmanager
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple

from PIL import Image
from websockets.asyncio.client import connect

from freefall.config import Config
from freefall.providers.fake import FakeProvider
from freefall.server import serve

WIDTH, HEIGHT = 640, 400
HEADER = struct.Struct(">BdI")  # kind, client clock, seq (protocol x-media)
RESERVED_PORTS = {8770, 8771}  # the installed brain and the speech helper


def free_port() -> int:
    while True:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        if port not in RESERVED_PORTS:
            return port


class StubClaude(FakeProvider):
    """Claude with a set delay before its answer. Counts asks and cancels."""

    name = "claude-plan:stub"

    def __init__(self, answer: str = 'done "stub"\n', delay_s: float = 0.9, first: str | None = None):
        super().__init__("stub", answer)
        self.answer = answer
        self.first = first  # the answer to the very first ask, so a test can tell which answer ran
        self.delay_s = delay_s
        self.asks: list[float] = []  # when each request began
        self.live = 0
        self.answered_at: float | None = None
        self.cancelled_at: float | None = None

    def warm(self, system: str) -> None:
        """Like ClaudePlanProvider.warm: the standby processes start when the Mac connects."""

    async def stream(self, *_, **__):
        self.asks.append(time.perf_counter())
        answer = self.first if self.first is not None and len(self.asks) == 1 else self.answer
        self.live += 1
        try:
            await asyncio.sleep(self.delay_s)
            self.answered_at = time.perf_counter()
            yield answer
        except (asyncio.CancelledError, GeneratorExit):
            self.cancelled_at = time.perf_counter()
            raise
        finally:
            self.live -= 1


def use_claude(monkeypatch, claude: StubClaude) -> None:
    """Every `get_provider` the brain imported now returns `claude`, wherever it was imported.

    The real `claude` is out of reach too: not on PATH, and no process can be started under that name.
    """
    from freefall import providers

    real = providers.get_provider
    for mod in list(sys.modules.values()):
        if getattr(mod, "__name__", "").startswith("freefall") and getattr(mod, "get_provider", None) is real:
            monkeypatch.setattr(mod, "get_provider", lambda spec, config=None: claude)
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.delenv("FREEFALL_CLAUDE_BIN", raising=False)

    async def no_process(program, *_, **__):
        raise AssertionError(f"the test brain tried to start {program!r}; only the stub may answer")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", no_process)


def element(n: int, role: str, x: int, y: int, **text) -> dict:
    return {"n": n, "role": role, "x": x, "y": y, "w": 80, "h": 24, **text}


# A mail window: Reply and Reply All are near names, Send is the risky one.
REPLY, REPLY_ALL, SEND = 1, 2, 6
MAIL_TABLE = [
    element(REPLY, "AXButton", 20, 40, title="Reply"),
    element(REPLY_ALL, "AXButton", 110, 40, title="Reply All"),
    element(3, "AXButton", 200, 40, title="Forward"),
    element(4, "AXButton", 290, 40, title="Archive"),
    element(5, "AXButton", 380, 40, title="Delete"),
    element(SEND, "AXButton", 20, 120, title="Send"),
    element(7, "AXTextField", 20, 200, placeholder="Search"),
]
MAIL_MENU = [
    {"path": ["File", "New Message"], "keys": "cmd+n", "enabled": True},
    {"path": ["Message", "Mark as Read"], "keys": "cmd+shift+u", "enabled": True},
]


class Seen(NamedTuple):
    kind: str
    data: dict
    t: float  # when the client received it


class InstantClient:
    def __init__(self, ws):
        self.ws = ws
        self.events: list[Seen] = []
        self.seq = 0
        self._news = asyncio.Condition()
        self._reader = asyncio.create_task(self._read())

    async def _read(self):
        async for raw in self.ws:
            if isinstance(raw, bytes):
                continue  # agent voice
            event = json.loads(raw)
            self.events.append(Seen(event["type"], event["data"], time.perf_counter()))
            if event["type"] == "computer.commands":
                cmds = event["data"]["cmds"]
                await self.send(
                    "computer.command.results",
                    results=[{"cmd_id": c["cmd_id"], "at": time.perf_counter(), "ok": True} for c in cmds],
                )
            async with self._news:
                self._news.notify_all()

    async def send(self, kind: str, **data) -> float:
        """Send an event; returns the client clock at the moment of sending."""
        t = time.perf_counter()
        await self.ws.send(json.dumps({"type": kind, "data": data}))
        return t

    # What a Mac sends.
    async def hello(self):
        screen = {"id": 1, "width_pt": WIDTH, "height_pt": HEIGHT, "scale": 1, "origin": [0, 0]}
        await self.send(
            "session.create",
            client="instant-test-client/1",
            displays=[screen],
            modes=["dry-run", "background"],
            mode="background",
            capture="screen",
            capabilities=["ax.elements"],
        )
        await self.wait_for("session.created", what="session.created after session.create")

    async def frame(self):
        self.seq += 1
        buf = BytesIO()
        Image.new("RGB", (WIDTH, HEIGHT), "white").save(buf, "JPEG")
        await self.ws.send(HEADER.pack(1, time.perf_counter(), self.seq) + buf.getvalue())
        await self.send("media.frame.meta", seq=self.seq, display=1, scale=1, changed_rect=[0, 0, WIDTH, HEIGHT])

    async def table(self, elements=MAIL_TABLE, *, app="Mail", bundle="com.apple.mail"):
        await self.send(
            "ax.elements",
            table="t1",
            frame_seq=self.seq,
            frame=[WIDTH, HEIGHT],
            app=app,
            bundle=bundle,
            elements=elements,
        )

    async def menu(self, items=MAIL_MENU, *, app="Mail", bundle="com.apple.mail"):
        await self.send("ax.menu", app=app, bundle=bundle, items=items)

    async def speech(self, text: str, *, final: bool = False) -> float:
        return await self.send(
            "input.speech", utterance="u_1", text=text, final=final, pointer={"x": 320, "y": 200}
        )

    async def off(self) -> float:
        """He turned Freefall off: everything stops, like Esc twice."""
        return await self.send("computer.input.nack", scope="escape", cmd_ids=[], released=[])

    async def answer(self, confirm_id: str, approved: bool):
        await self.send("confirm.reply", confirm_id=confirm_id, approved=approved)

    # What it got.
    def mark(self) -> int:
        return len(self.events)

    def lines(self, since: int = 0) -> list[str]:
        return [c["line"] for e in self.events[since:] if e.kind == "computer.commands" for c in e.data["cmds"]]

    async def wait_for(self, kinds, *, what: str, within: float = 3.0, since: int = 0, where=None) -> Seen:
        """The first event of one of `kinds` after index `since`; says what it waited for if none comes."""
        kinds = (kinds,) if isinstance(kinds, str) else kinds

        def find():
            for e in self.events[since:]:
                if e.kind in kinds and (where is None or where(e.data)):
                    return e

        try:
            async with asyncio.timeout(within):
                async with self._news:
                    return await self._news.wait_for(find)
        except TimeoutError:
            got = [f"{e.kind}[{e.data.get('code') or e.data.get('label') or ''}]" for e in self.events]
            raise AssertionError(f"waited {within:.1f} s for {what}; events so far: {', '.join(got)}") from None

    async def close(self):
        self._reader.cancel()
        await asyncio.gather(self._reader, return_exceptions=True)
        await self.ws.close()


async def wait_until(test, *, what: str, within: float = 3.0):
    """Poll `test()` until it is true; says what it waited for if it never is."""
    end = time.perf_counter() + within
    while not test():
        if time.perf_counter() > end:
            raise AssertionError(f"waited {within:.1f} s for {what}")
        await asyncio.sleep(0.005)


@asynccontextmanager
async def running_brain(log=False):
    """The real brain on a free port, HOME in a temporary folder, and a Mac client with a mail window on screen."""
    port = free_port()
    old_home = os.environ.get("HOME")
    # /tmp keeps the unix control socket path under the 104 character limit.
    with TemporaryDirectory(dir=None if sys.platform == "win32" else "/tmp") as home:
        os.environ["HOME"] = home
        # Config's data_dir default was fixed when it was imported, so it is set here, inside the temporary home.
        cfg = Config(
            provider="claude-plan:claude-sonnet-5-5", decider="local", stt="fake:search", data_dir=str(Path(home) / ".freefall"),
            log_sessions=log, runs_dir=str(Path(home) / "runs"),
        )
        brain = asyncio.create_task(serve("127.0.0.1", port, cfg))
        client = None
        try:
            end = time.perf_counter() + 5
            while client is None:
                try:
                    client = InstantClient(await connect(f"ws://127.0.0.1:{port}/v1/session", proxy=None))
                except OSError:
                    if brain.done() or time.perf_counter() > end:
                        raise AssertionError(f"the brain did not listen on port {port} within 5 s") from None
                    await asyncio.sleep(0.02)
            await client.hello()
            await client.frame()
            await client.table()
            await client.menu()
            await asyncio.sleep(0.05)  # the table and menu are in before the first words
            yield client
        finally:
            if client:
                await client.close()
            brain.cancel()
            await asyncio.gather(brain, return_exceptions=True)
            if old_home is None:
                os.environ.pop("HOME", None)
            else:
                os.environ["HOME"] = old_home
