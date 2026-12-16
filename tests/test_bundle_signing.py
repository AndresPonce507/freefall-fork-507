"""A plain rebuild signs with the stable local identity once its keychain exists."""

import os
import shutil
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _stub(path, body=""):
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


def test_rebuild_signs_with_the_local_identity_when_its_keychain_exists(tmp_path):
    app, bin_dir, out, home = (tmp_path / n for n in ("app", "bin", "out", "home"))
    for folder in (app / "scripts", bin_dir, out, home / "Library/Keychains"):
        folder.mkdir(parents=True)
    shutil.copy(ROOT / "app/scripts/bundle.sh", app / "scripts/bundle.sh")
    shutil.copytree(ROOT / "app/Resources", app / "Resources")
    _stub(app / "scripts/local-identity.sh", "echo STABLE-SHA\n")
    for name in ("FreefallApp", "FixtureApp", "freefall-client"):
        (out / name).touch()
    (home / "Library/Keychains/freefall-signing.keychain-db").touch()
    log = tmp_path / "codesign.log"
    _stub(bin_dir / "swift", f'case "$*" in *show-bin-path*) echo {out};; esac\n')
    _stub(bin_dir / "codesign", f'echo "$*" >> {log}\n')
    _stub(bin_dir / "security", "echo '\"/login.keychain-db\"'\n")
    env = {k: v for k, v in os.environ.items() if not k.startswith("FREEFALL_")}
    env.update(HOME=str(home), PATH=f"{bin_dir}:{os.environ['PATH']}")
    subprocess.run(
        ["sh", str(app / "scripts/bundle.sh")],
        env=env,
        cwd=tmp_path,
        check=True,
        capture_output=True,
        timeout=60,
    )
    signed = log.read_text()
    assert "STABLE-SHA" in signed
    assert "--sign -" not in signed
