"""Words that were not for the Mac: Claude answers `done "not for me"` and nothing is said, asked or kept."""
from __future__ import annotations

import asyncio
import re

NOT_FOR_ME = "not for me"  # the task's last note: the app drops a done row that ends with it
SIGN = "Not for me?"  # the quiet word in the capsule when the words held something the Mac can do
SIGN_S = 2.5
_ACTION = re.compile(
    r"\b(?:play|open|scroll|close|click|press|tap|next|previous|back|search|type|write|go|show|stop|pause|reply|send|delete|save|zoom|copy|paste|"
    r"undo|find|refresh|reload|mute|bigger|smaller|larger|louder|quieter|again|up|down|make|read|turn|quit|start|switch|select|"
    r"abre|abrir|cierra|cerrar|busca|buscar|escribe|reproduce|baja|sube|siguiente|anterior|atr[aá]s|vuelve|ve|haz|pon|env[ií]a|borra|guarda|"
    r"copia|pega|recarga|actualiza|silencia|lee|cambia|mira|muestra|grande|peque[ñn]o|otra vez)\b",
    re.IGNORECASE,
)


def said_not_for_me(summary: str | None) -> bool:
    """`done "not for me"`, in any case and with any end mark."""
    return (summary or "").strip(" .!\"'").lower() == NOT_FOR_ME


def could_act(words: str) -> bool:
    """His words hold a thing the Mac can do ("next", "go back", "busca"): ignoring them gets a sign, never silence."""
    return _ACTION.search(words) is not None


async def show(s, job) -> None:
    """Once the ignored task is over: the sign in the capsule for SIGN_S, then Listening again, unless something else began."""
    await asyncio.wait([job])
    if s.current is None:
        await s.label("Working", SIGN)
        await asyncio.sleep(SIGN_S)
        if s.current is None and s.status == "Working":
            await s.label("Listening")


def settle(s, b, t, ran, result) -> bool:
    """The note a finished request leaves. True when it was ignored (it had done nothing): its row ends with NOT_FOR_ME and its words never join the next request."""
    ignored = b.overheard and not ran
    s.tasks.note(NOT_FOR_ME if ignored else result.summary or result.status, t.id)
    if ignored:
        s.claude_ask = None
        if could_act(t.title):
            s.signoff = asyncio.create_task(show(s, s.job))
    return ignored
