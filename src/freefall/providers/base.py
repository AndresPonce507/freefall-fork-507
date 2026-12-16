"""Provider contract shared by every model adapter.

A provider streams plain text. The brain parses complete command lines out of
that text while the model is still writing, so adapters must yield text
deltas as soon as they arrive and never buffer the whole reply.

Adapter conventions:

- Module exposes `create(model: str, config) -> Provider`. `config` is a
  `freefall.config.Config`.
- Set `self.timing` (a `StreamTiming`) at the start of every `stream()` call so
  the brain can split transport time from inference time. Optional: the brain
  falls back to first-token time if it is missing.
- Never log or raise with a key or token in the message.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import AsyncIterator, Protocol, Sequence, runtime_checkable

from ..types import Frame, Message, ToolSpec

__all__ = [
    "Frame",
    "Message",
    "ToolSpec",
    "Provider",
    "StreamTiming",
    "ProviderError",
    "STABLE_FIRST",
]


# The first line of a request that begins with a part which stays the same from ask to ask, up to a blank line.
# It is always the same, so what the Claude CLI makes of the start of a request (a fingerprint in its cache key)
# never changes with the words.
STABLE_FIRST = "The screen as it is now, then his request."


class ProviderError(RuntimeError):
    """Raised for HTTP or protocol errors. The message is scrubbed of
    configured keys and token shapes (`freefall.redact`) as a backstop;
    adapters should still never put a key in it."""

    def __init__(self, *args: object) -> None:
        from ..redact import redact

        super().__init__(*(redact(a) if isinstance(a, str) else a for a in args))


class Ended(ProviderError):
    """An answer that ends the request: a refusal, a limit, a sign-in error or no connection. Asking again changes nothing."""


@dataclass
class StreamTiming:
    """Wall-clock marks (time.monotonic seconds) for one streamed request."""

    request_start: float = field(default_factory=time.monotonic)
    headers_at: float | None = None  # response headers received (transport done)
    first_token_at: float | None = None  # first non-empty text delta
    done_at: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    hidden_tokens: int | None = None  # output tokens the text does not account for (thinking), at 4 characters a token

    def mark_tokens(self, input_tokens: int | None, output_tokens: int | None, chars: int) -> None:
        self.input_tokens, self.output_tokens = input_tokens, output_tokens
        self.hidden_tokens = None if output_tokens is None else max(0, output_tokens - -(-chars // 4))

    def mark_headers(self) -> None:
        if self.headers_at is None:
            self.headers_at = time.monotonic()

    def mark_token(self) -> None:
        if self.first_token_at is None:
            self.first_token_at = time.monotonic()

    def mark_done(self) -> None:
        self.done_at = time.monotonic()


@runtime_checkable
class Provider(Protocol):
    name: str  # "claude-plan:claude-sonnet-5-5"
    supports_images: bool
    supports_audio_in: bool

    def stream(
        self,
        messages: list[Message],
        *,
        images: Sequence[Frame] = (),
        tools: Sequence[ToolSpec] = (),
        max_tokens: int = 800,
    ) -> AsyncIterator[str]:
        """Yield text deltas. Implemented as `async def ... yield`."""
        ...
