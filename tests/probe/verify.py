"""Independent checks on the shipped DEX and resources, including a split-only string."""
from pathlib import Path
import os
import subprocess
import sys

tools = Path(os.getenv("ANDROID_HOME", Path.home() / "Android/Sdk")) / "build-tools/37.0.0"
apk = sys.argv[2]
dex = subprocess.check_output([tools / "dexdump", "-d", apk], text=True)
resources = subprocess.check_output([tools / "aapt2", "dump", "resources", apk], text=True)
if 'const-string v0, "after"' not in dex or 'const-string v0, "before"' in dex:
    sys.exit("Unexpected probe method")
if '() "DefaultMarker"' not in resources or '(fr) "FrancaisMarker"' not in resources:
    sys.exit("Lost a probe resource")
