"""Install a local pre-push check for this clone only. Does not change GitHub settings."""
from pathlib import Path
import subprocess
import sys
import os

RULE=b"""#!/bin/sh
# Mycelium local main guard
while read -r local_ref local_sha remote_ref remote_sha
do
    if [ "$remote_ref" = "refs/heads/main" ]; then
        echo 'Mycelium blocks changes to main from this clone. Push a topic branch and open a pull request.' >&2
        exit 1
    fi
done
exit 0
"""


def git(*args):
    return subprocess.check_output(["git",*args],text=True).strip()


def install():
    root=Path(git("rev-parse","--show-toplevel")).resolve()
    if root!=Path(__file__).resolve().parent:
        raise RuntimeError("Run from the root of the intended clone")
    if subprocess.run(["git","config","--get","core.hooksPath"],stdout=subprocess.DEVNULL).returncode!=1:
        raise RuntimeError("A custom hooks path is configured. No changes were made.")
    dest=Path(git("rev-parse","--git-path","hooks/pre-push"))
    if not dest.is_absolute():
        dest=Path.cwd()/dest
    if dest.is_symlink() or dest.parent.is_symlink():
        raise RuntimeError("Refusing to modify a linked hook")
    dest.parent.mkdir(parents=True,exist_ok=True)
    if dest.exists():
        if dest.read_bytes()!=RULE:
            raise RuntimeError("Existing hook preserved. Review it before integrating this guard.")
    else:
        with dest.open("xb") as f:
            f.write(RULE)
    dest.chmod(0o755)
    print("Pre-push guard installed in",root)
    print("Local only. Other clones, web edits and pushes with --no-verify are outside its scope.")


if __name__=="__main__":
    try:
        install()
    except (RuntimeError,subprocess.CalledProcessError,OSError) as exc:
        sys.exit(str(exc))
