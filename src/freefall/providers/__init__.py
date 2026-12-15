"""Provider registry: "vendor:model" -> Provider instance (lazy imports)."""
from __future__ import annotations

import functools
import importlib
import inspect
import logging
from typing import Any

from ..config import Config, split_spec
from .base import Frame, Message, Provider, ProviderError, StreamTiming, ToolSpec

__all__ = ["get_provider", "VENDORS", "Provider", "Message", "Frame", "ToolSpec", "StreamTiming", "ProviderError"]

log = logging.getLogger("freefall.providers")

# vendor alias -> module name inside freefall.providers
VENDORS: dict[str, str] = {"claude-plan": "claude_plan", "claude": "claude_plan", "fake": "fake"}


def instantiate(module: Any, suffix: str, rest: str, config: Config) -> Any:
    """Call module.create(rest, config) or fall back to a `*<suffix>` class."""
    create = getattr(module, "create", None)
    if callable(create):
        return create(rest, config)
    for _, cls in inspect.getmembers(module, inspect.isclass):
        if cls.__module__ == module.__name__ and cls.__name__.endswith(suffix):
            params = inspect.signature(cls).parameters
            kwargs: dict[str, Any] = {}
            if "model" in params:
                kwargs["model"] = rest
            if "config" in params:
                kwargs["config"] = config
            return cls(**kwargs)
    raise ValueError(f"{module.__name__} has no create() or *{suffix} class")


@functools.cache
def _warn_old_vendor(vendor: str) -> None:  # once per old vendor: a request asks every time, the vendor is never printed
    log.warning("A model other than your Claude plan was asked for; Freefall uses your Claude plan.")


def get_provider(spec: str, config: Config | None = None) -> Provider:
    """Any spec that is not the Claude plan or `fake` (an old config or app choice) becomes the Claude plan."""
    config = config or Config()
    vendor, model = split_spec(spec)
    if vendor not in VENDORS:
        _warn_old_vendor(vendor)
        vendor, model = "claude-plan", ""
    return instantiate(importlib.import_module(f"{__name__}.{VENDORS[vendor]}"), "Provider", model, config)
