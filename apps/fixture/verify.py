"""Independent acceptance check on the packaged assets."""
import sys
from zipfile import ZipFile

with ZipFile(sys.argv[1]) as before, ZipFile(sys.argv[2]) as after:
    if before.read("assets/greeting.txt") != b"Hello, Android!\n":
        sys.exit("Unexpected original greeting")
    if after.read("assets/greeting.txt") != b"Hello, DroidWorks!\n":
        sys.exit("Patched greeting missing")
    for name in ("AndroidManifest.xml", "resources.arsc"):
        if before.read(name) != after.read(name):
            sys.exit(f"Unrelated change in {name}")
