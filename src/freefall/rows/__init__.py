"""Quick rows by area, one module each (each has `ROWS`, a tuple of `quick.Row`); quick.py tries them after its own."""
from __future__ import annotations

from . import browser, system, windows

ALL = windows.ROWS + browser.ROWS + system.ROWS
