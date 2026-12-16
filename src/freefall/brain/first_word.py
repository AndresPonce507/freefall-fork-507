"""A request never stands still without a word: the planner's first words must come in FIRST_WORD_S."""
import asyncio
from collections.abc import AsyncIterator

from ..issues import SILENT

FIRST_WORD_S = 5.0  # a first word takes 1 to 2.5 s; real use once waited 8.4 s for none


async def within(stream: AsyncIterator[str], watch: bool) -> AsyncIterator[str]:
    """The text of `stream`. With `watch`, no first text in FIRST_WORD_S raises TimeoutError: the turn asks again, once."""
    chunks = aiter(stream)
    try:
        first = await asyncio.wait_for(anext(chunks), FIRST_WORD_S if watch else None)
    except StopAsyncIteration:
        return
    except TimeoutError:
        if not watch:
            raise
        raise TimeoutError(f"{SILENT}{FIRST_WORD_S:g} s") from None
    yield first
    async for chunk in chunks:
        yield chunk
