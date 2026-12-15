"""Which program Freefall trusts and runs as the Claude CLI.

A CLI is trusted only when it, its folder and what a symlink points to are owned by root, an
admin or this user and cannot be replaced by anyone else. Every CLI command then runs with that
one path and a trimmed environment (no API keys).
"""
from __future__ import annotations

import atexit
import os
from glob import glob
from pathlib import Path

# Groups whose members can already act as root (macOS): a folder they may write
# to is as trusted as a root-owned one. Homebrew's /opt/homebrew/bin is admin-writable.
_TRUSTED_GIDS = {0, 80}  # wheel, admin
_SYSTEM_PATH = ["/usr/bin", "/bin", "/usr/sbin", "/sbin"]


def _candidate_dirs(home: Path) -> list[str]:
    """Where `claude` usually lives. Searched before PATH, so an earlier PATH
    folder cannot shadow a normal install."""
    dirs = [str(home / ".local/bin"), "/opt/homebrew/bin", "/usr/local/bin", str(home / ".npm-global/bin"),
            str(home / ".bun/bin"), str(home / ".volta/bin"), str(home / ".cargo/bin")]
    dirs += sorted(glob(str(home / ".nvm/versions/node/*/bin")), reverse=True)
    return dirs


def ownership_issue() -> str | None:
    """Windows needs a native ownership check before we can trust a CLI."""
    if not hasattr(os, "getuid"):
        return "Freefall could not find a trusted Claude CLI because file ownership checks are unavailable on this platform."
    return None


def _safe_owner(path: Path) -> bool:
    """Owned by root or this user, not writable by others (or by a group that is not wheel/admin)."""
    if ownership_issue():
        return False
    try:
        st = path.stat()
    except OSError:
        return False
    if st.st_uid not in (0, os.getuid()) or st.st_mode & 0o002:
        return False
    return not (st.st_mode & 0o020) or st.st_gid in _TRUSTED_GIDS


def trusted_executable(path: str | Path) -> str | None:
    """`path` itself (absolute, unresolved) when it is an executable file that
    nobody but root, admins or this user can replace: the file, its folder,
    and the file and folder a symlink points to. Else None."""
    p = Path(path)
    if not p.is_absolute():
        return None
    try:
        real = p.resolve(strict=True)
    except (OSError, RuntimeError):
        return None
    if not real.is_file() or not os.access(real, os.X_OK):
        return None
    if all(_safe_owner(x) for x in {p.parent, real, real.parent}):
        return str(p)
    return None


def _path_dirs(env: dict[str, str]) -> list[str]:
    """PATH folders that may be searched: absolute only, never empty, relative or the current folder."""
    try:
        cwd = os.path.realpath(os.getcwd())
    except OSError:
        cwd = None
    out = []
    for entry in env.get("PATH", "").split(os.pathsep):
        if not entry or not os.path.isabs(entry) or os.path.realpath(entry) == cwd:
            continue
        out.append(entry)
    return out



# Environment the Claude CLI gets: what it needs to run and reach the network,
# never an API key or anything else.
_ENV_KEEP = {"HOME", "USER", "LOGNAME", "SHELL", "TMPDIR", "LANG", "TERM", "SSL_CERT_FILE",
             "SSL_CERT_DIR", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "ALL_PROXY", "https_proxy", "http_proxy",
             "no_proxy", "all_proxy", "__CF_USER_TEXT_ENCODING"}


def child_env(claude: str, env: dict[str, str] | None = None, home: Path | None = None) -> dict[str, str]:
    """A trimmed environment for Claude. PATH holds only trusted folders: where
    `claude` was found, where it really lives (an npm install runs
    `#!/usr/bin/env node`), the usual install folders and the system ones."""
    env = os.environ if env is None else env
    out = {k: v for k, v in env.items() if k in _ENV_KEEP or k.startswith("LC_")}
    folders = [os.path.dirname(claude), os.path.dirname(os.path.realpath(claude)),
               *_candidate_dirs(home or Path.home()), *_SYSTEM_PATH]
    path: list[str] = []
    for f in folders:
        if f not in path and os.path.isdir(f) and _safe_owner(Path(f)):
            path.append(f)
    out["PATH"] = os.pathsep.join(path)
    return out


_LIVE_PIDS: set[int] = set()  # Claude processes running now; the brain's exit ends them


@atexit.register
def _kill_leftovers() -> None:
    for pid in list(_LIVE_PIDS):
        try:
            os.kill(pid, 15)
        except OSError:
            pass
