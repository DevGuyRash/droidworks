#!/usr/bin/env python3
"""Simulate only the GitHub Releases network boundary."""
import hashlib
import json
from pathlib import Path
import shutil
import sys

args = sys.argv[1:]
remote = Path("remote")
if args[0] == "api" and args[1].endswith("/commits/main"):
    print("a" * 40)
elif args[0] == "api" and "--slurp" in args:
    assets = [dict(name=p.name, size=p.stat().st_size, state="uploaded",
                   digest="sha256:" + hashlib.sha256(p.read_bytes()).hexdigest()) for p in remote.iterdir()]
    print(json.dumps([[dict(tag_name=Path("tag").read_text(), draft=False,
                            target_commitish="a"*40, assets=assets)]]))
elif args[0] == "api":
    if remote.exists():
        print(Path("tag").read_text())
elif args[:2] == ["release", "create"]:
    remote.mkdir()
    Path("tag").write_text(args[2])
    for asset in args[3:5]:
        shutil.copy(asset, remote)
elif args[:2] == ["release", "download"]:
    assert args[2] == Path("tag").read_text()
    if "-O" in args:
        sys.stdout.buffer.write((remote / args[args.index("--pattern") + 1]).read_bytes())
        sys.exit(0)
    for asset in remote.iterdir():
        shutil.copy(asset, args[args.index("--dir") + 1])
else:
    sys.exit("Unexpected GitHub request")
