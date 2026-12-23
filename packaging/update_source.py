"""Updates a copy that runs from its source (update.bat). .venv and everything of your own stays.

Not for installed copies: those update themselves from the page (chessreview/update.py)."""
from __future__ import annotations

import http.client
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from chessreview import __version__                                         # noqa: E402
from chessreview.download import DownloadError, download, fetch             # noqa: E402
from chessreview.update import base, parse                                  # noqa: E402


def stop_app(port: int = 5000) -> None:
    """Close the app that start.bat started. An installed copy has an id: that one is left alone."""
    def ask(path, data=None):
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data,
                                         headers={"X-Chess-Review": "1", "Content-Type": "application/json"})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))     # never through a proxy
        return json.loads(opener.open(request, timeout=3).read())
    try:
        app = ask("/api/app")
        if app.get("app") == "chess-review" and not app.get("id"):
            ask("/api/quit", b"{}")
            time.sleep(2)
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        pass


def replace(new: Path, old: Path) -> None:
    """Put the new files in place. The app's folder is swapped as a whole, so that nothing of the old one is left."""
    shutil.move(ROOT / "chessreview", old)
    try:
        shutil.move(new / "chessreview", ROOT / "chessreview")
    except OSError:
        shutil.rmtree(ROOT / "chessreview", ignore_errors=True)
        shutil.move(old, ROOT / "chessreview")
        raise
    for f in sorted(p for p in new.rglob("*") if p.is_file()):
        target = ROOT / f.relative_to(new)
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(f, target)


def main() -> int:
    work = ROOT / ".update"
    try:
        if (ROOT / ".git").exists():
            if not shutil.which("git"):
                raise DownloadError("This folder was made with git, but git is not on this computer.")
            stop_app()
            if subprocess.run(["git", "pull", "--ff-only"], cwd=ROOT).returncode:
                raise DownloadError("git could not update this folder.")
        else:
            release = json.loads(fetch(f"{base()}/release.json"))
            if parse(release["version"]) <= parse(__version__):
                print(f"You already have the newest version ({__version__}).")
                return 0
            print(f"Downloading version {release['version']}...")
            shutil.rmtree(work, ignore_errors=True)
            download(f"{base()}/ChessReview-source.zip", work / "new.zip", release["source"]["sha256"])
            with zipfile.ZipFile(work / "new.zip") as z:
                z.extractall(work / "new")
            stop_app()
            replace(next((work / "new").iterdir()), work / "old")
        print("Installing...")
        if subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check", "-e", str(ROOT)],
                          cwd=ROOT).returncode:
            raise DownloadError("The new packages could not be installed. Double-click setup.bat to try again.")
    except (DownloadError, OSError, ValueError, KeyError, zipfile.BadZipFile) as e:
        print(f"Not updated: {e}")
        return 1
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print('Chess Review is up to date. Double-click "Chess Review" on your desktop to start it.')
    return 0


if __name__ == "__main__":
    sys.exit(main())
