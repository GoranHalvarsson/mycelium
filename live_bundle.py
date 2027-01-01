"""Build the private Sprite release from an explicit list of runtime files."""
import argparse
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from mycelium import showcase

FILES = ("assets.sh", *("mycelium/" + name for name in (
    "__init__.py", "memory.py", "agent.py", "local.py", "github.py", "living.py",
    "living.html", "showcase.py", "limits.py", "live.py", "live_web.py", "live.html.in")))


def bundle(target, recording=None):
    approved = showcase.build_page(recording) if recording else None
    with ZipFile(target, "x", ZIP_DEFLATED) as out:
        for name in FILES:
            out.write(Path(__file__).parent / name, name)
        if approved:
            out.writestr("replay.html", approved)
    return sha256(Path(target).read_bytes()).hexdigest()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("target", type=Path)
    cli.add_argument("--recording", type=Path)
    args = cli.parse_args()
    print(bundle(args.target, args.recording))
