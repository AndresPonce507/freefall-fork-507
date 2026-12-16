"""Typed text is a finished sentence of his: it is decided like one said, minus the filters made for what the ear mishears (fragments, noise, lead-ins)."""
import asyncio
from itertools import count

PREFIX = "typed_"
_ids = count(1)


def is_typed(h) -> bool:
    return (h.uid or "").startswith(PREFIX)


class Typed:
    async def _replace_finals(self) -> None:
        """A new request ends the unfinished ones before it, a Mac-only run too."""
        old = [t for t in self.finals if not t.done()]
        for t in old:
            t.cancel()
        await asyncio.gather(*old, return_exceptions=True)

    async def typed(self, text: str, asked=()) -> None:
        """Runs `Ears._final` on the text, so a typed request replaces a running task, answers a question and tries the Mac first, as speech does."""
        h = self._new(f"{PREFIX}{next(_ids)}")
        h.sealed = True
        await self._dont(h.uid, text, True)  # a no to a question answers it at once, outside the lock the run that asked may hold
        if self.said_no != h.uid:
            await self._replace_finals()
        self._spawn(self.finals, self._final, h, text, asked)
