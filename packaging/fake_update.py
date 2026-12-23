"""For testing updates: python packaging/fake_update.py DIST VERSION

Changes the release in the folder DIST into a newer version of the same app."""
import hashlib
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

dist, version = Path(sys.argv[1]), sys.argv[2]
old, new = dist / "ChessReview-app.zip", dist / "new.zip"
with zipfile.ZipFile(old) as a, zipfile.ZipFile(new, "w", zipfile.ZIP_DEFLATED) as b:
    for name in a.namelist():
        data = a.read(name)
        if name == "chessreview/__init__.py":
            data = re.sub(rb'__version__ = ".*?"', b'__version__ = "' + version.encode() + b'"', data)
        elif name == "VERSION":
            data = version.encode()
        elif name.startswith("chessreview/__pycache__/__init__."):
            continue        # compiled from the old version
        b.writestr(name, data)
shutil.move(new, old)
release = json.loads((dist / "release.json").read_text())
release["version"] = version
release["app"]["sha256"] = hashlib.sha256(old.read_bytes()).hexdigest()
(dist / "release.json").write_text(json.dumps(release))
