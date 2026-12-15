"""Decider registry.

Specs:
  local                          offline heuristics on this Mac (default, no network)
  fake                           scripted answers for tests

Any other spec (an old config) is the local decider.
"""
from __future__ import annotations

import importlib
import logging

from ..config import Config, split_spec
from ..providers import instantiate
from .base import Answer, Decider, Question

__all__ = ["get_decider", "Answer", "Decider", "Question", "DECIDERS"]

log = logging.getLogger("freefall.decide")

DECIDERS: dict[str, str] = {"local": "local", "heuristic": "local", "none": "local", "fake": "fake"}


def get_decider(spec: str, config: Config | None = None) -> Decider:
    config = config or Config()
    kind, rest = split_spec(spec)
    if kind not in DECIDERS:
        log.warning("A safety checker other than the one on this Mac was asked for; Freefall uses the one on this Mac.")
        kind, rest = "local", ""
    return instantiate(importlib.import_module(f"{__name__}.{DECIDERS[kind]}"), "Decider", rest, config)
