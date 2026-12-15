"""Every test runs in its own home folder, never the real ~/.freefall.

Freefall reads HOME when its modules are first imported (the default data
folder and the config paths) and again at call time (the control socket).
Test modules are imported during collection, after this file and before any
fixture, so HOME is pointed at a session folder here first. The autouse
fixture then gives each test its own short folder and points the import-time
defaults at it. A test that sets HOME itself keeps its own value. No test sees his FREEFALL_* settings or a ./freefall.toml.
"""

import atexit
import importlib
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

# Short paths: a unix control socket path must stay under 104 characters.
SHORT_ROOT = None if sys.platform == "win32" else "/tmp"
REAL_HOME = Path(os.path.expanduser("~"))  # read before anything here changes HOME
SESSION_HOME = Path(tempfile.mkdtemp(prefix="ff-session-", dir=SHORT_ROOT))
atexit.register(shutil.rmtree, SESSION_HOME, True)
for _name in ("HOME", "USERPROFILE"):  # Windows reads USERPROFILE, not HOME
    os.environ[_name] = str(SESSION_HOME)

# Imported after HOME is set, so its defaults are the session folder.
config = importlib.import_module("freefall.config")


def _set_default_data_dir(monkeypatch, folder):
    """Config's data_dir default is a value of __init__, fixed when the class is made."""
    init = config.Config.__init__
    names = init.__code__.co_varnames[1 : init.__code__.co_argcount]
    defaults = list(init.__defaults__)
    defaults[names.index("data_dir") - len(names) + len(defaults)] = folder
    monkeypatch.setattr(init, "__defaults__", tuple(defaults))


@pytest.fixture(autouse=True)
def mac_apps(monkeypatch):
    """The apps this pretend Mac has: tests never look at the real /Applications."""
    apps = importlib.import_module("freefall.apps")
    names = ["Notes", "Mail", "Safari", "Google Chrome", "Spotify", "WhatsApp", "System Settings", "Messages", "Calendar"]
    monkeypatch.setattr(apps, "installed", lambda: names)


@pytest.fixture
def real_home():
    return REAL_HOME


@pytest.fixture(autouse=True)
def own_home(monkeypatch):
    """This test's home folder. Its data folder is home/.freefall. Removed after the test."""
    home = Path(tempfile.mkdtemp(prefix="ff-", dir=SHORT_ROOT))
    try:
        for name in ("HOME", "USERPROFILE"):
            monkeypatch.setenv(name, str(home))
        monkeypatch.setattr(config, "CONFIG_PATHS", [home / ".config" / "freefall" / "config.toml"])  # no ./freefall.toml
        for name in [n for n in os.environ if n.startswith("FREEFALL_")]:  # nor his shell's settings
            monkeypatch.delenv(name)
        _set_default_data_dir(monkeypatch, str(home / ".freefall"))
        yield home
    finally:
        shutil.rmtree(home, ignore_errors=True)
