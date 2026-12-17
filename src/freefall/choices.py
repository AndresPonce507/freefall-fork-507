"""Which options a spoken request may choose from: the ones its words rule out are dropped before scoring."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .elements import ElementTable

if TYPE_CHECKING:
    from .reflex import _Option

BARE = frozenset({"skip"})  # a player's one button, said alone


def keep(options: list[_Option], words: str, app: str | None, table: ElementTable | None) -> list[_Option]:
    if words in BARE:
        return [o for o in options if o.role != "AXLink" and _skip_ad(o)]  # "Skip navigation" is not the player's Skip
    return options


def _skip_ad(option: _Option) -> bool:
    return option.named.words[:1] == ("skip",) and set(option.named.words[1:]) <= {"ad", "ads"}
