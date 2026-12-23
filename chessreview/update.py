"""Is there a newer version, and installing it.

Every release has a small file release.json (written by packaging/build.py) with the version, the notes and the
checksum of the app. The page asks /api/update; that reads the answer of the last check and, at most once a day,
looks again in the background. CHESS_REVIEW_NO_UPDATE_CHECK=1 turns the checks off.

Installing only works in an installed copy, started by packaging/launch.py. That keeps every version in its own
folder: this module unpacks the new one next to the running one, writes its name to next.txt and stops with the code
RESTART. The launcher then starts the new version, or goes back to the old one when the new one does not work.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import traceback
import zipfile
from pathlib import Path
from typing import Optional

from flask import Flask, jsonify

from . import REPO, __version__
from .download import DATA, DownloadError, download, fetch

PAGE = f"https://github.com/{REPO}/releases/latest"
RESTART = 75                # exit code that asks the launcher to start next.txt (also in packaging/launch.py)
DAY, HOUR = 86400, 3600
CACHE = DATA / "update.json"


def parse(version: str) -> tuple[int, ...]:
    """'v1.10.2' -> (1, 10, 2). Anything that is not a plain version number is (0,): never newer."""
    m = re.fullmatch(r"v?(\d+(?:\.\d+){0,3})", str(version or "").strip())
    parts = [int(p) for p in m[1].split(".")] if m else [0]
    while len(parts) > 1 and not parts[-1]:
        parts.pop()
    return tuple(parts)


def base() -> str:
    return os.environ.get("CHESS_REVIEW_DOWNLOADS") or f"{PAGE}/download"


def root() -> Optional[Path]:
    """The folder of an installed copy; None when the app runs from its source."""
    r = os.environ.get("CHESS_REVIEW_ROOT")
    return Path(r) if r and Path(r, "installed.json").is_file() and os.access(r, os.W_OK) else None


class Updater:
    def __init__(self):
        self.lock = threading.Lock()
        self.checking = self.installing = False
        self.percent: Optional[int] = None
        self.error = os.environ.pop("CHESS_REVIEW_UPDATE_ERROR", None)   # the launcher went back to this version

    def known(self) -> dict:
        try:
            info = json.loads(CACHE.read_text(encoding="utf-8"))
            return info if isinstance(info, dict) else {}
        except (OSError, ValueError):
            return {}

    def look(self) -> dict:
        """What the newest release is, straight from GitHub. The answer is kept for a day."""
        info = json.loads(fetch(f"{base()}/release.json"))
        if parse(info["version"]) == (0,):
            raise ValueError("no version number")
        info = {"version": info["version"], "notes": info.get("notes"), "app": info.get("app"),
                "checked": time.time(), "again": time.time() + DAY}
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(info), encoding="utf-8")
        return info

    def check(self) -> None:
        """Look again if the last look is a day old. Never waits, never complains (offline, no release yet)."""
        if os.environ.get("CHESS_REVIEW_NO_UPDATE_CHECK") == "1" or self.known().get("again", 0) > time.time():
            return
        with self.lock:
            if self.checking:
                return
            self.checking = True

        def run():
            try:
                self.look()
            except Exception:
                try:
                    CACHE.parent.mkdir(parents=True, exist_ok=True)
                    CACHE.write_text(json.dumps({**self.known(), "again": time.time() + HOUR}), encoding="utf-8")
                except OSError:
                    pass
            finally:
                self.checking = False
        threading.Thread(target=run, daemon=True).start()

    def state(self) -> dict:
        info = self.known()
        available = parse(info.get("version")) > parse(__version__)
        return {"version": __version__, "latest": info.get("version"), "available": available,
                "can_install": available and bool(info.get("app")) and root() is not None,
                "notes": info.get("notes") if available else None, "url": PAGE, "error": self.error,
                "can_quit": True,
                "installing": self.installing, "percent": self.percent}

    def start(self) -> Optional[str]:
        """Begin installing; the reason when that is not possible."""
        home = root()
        if not home:
            return "This copy of Chess Review cannot update itself. Download the new version from the website."
        with self.lock:
            if self.installing:
                return None
            self.installing, self.percent, self.error = True, 0, None
        threading.Thread(target=self._run, args=(home,), daemon=True).start()
        return None

    def _run(self, home: Path) -> None:
        try:
            self.install(home)
        except DownloadError as e:
            self.error = str(e)
        except Exception as e:
            traceback.print_exc()
            self.error = f"The update could not be installed ({e}). Nothing was changed."
        else:
            time.sleep(0.5)     # let the page read the last answer
            os._exit(RESTART)   # running engines stop by themselves when their input closes
        self.installing, self.percent = False, None

    def install(self, home: Path) -> None:
        info = self.look()      # the checksum has to belong to the file of this moment
        if parse(info["version"]) <= parse(__version__):
            raise DownloadError("You already have the newest version.")
        app = info["app"]
        if not app or not re.fullmatch(r"[\w.-]+\.zip", app["name"]):
            raise DownloadError("This update has to be downloaded from the website.")
        name = "app-" + info["version"].lstrip("v")
        archive, tmp = home / (name + ".zip"), home / (name + ".new")

        def progress(done, total):
            self.percent = min(99, 100 * done // total) if total else None
        shutil.rmtree(tmp, ignore_errors=True)
        try:
            download(f"{base()}/{app['name']}", archive, app["sha256"], progress)
            with zipfile.ZipFile(archive) as z:
                for member in z.namelist():     # extractall also drops "..", this says it out loud
                    if member.startswith(("/", "\\")) or ".." in Path(member).parts or ":" in member:
                        raise DownloadError("The update contains something unexpected. Nothing was changed.")
                z.extractall(tmp)
            if not (tmp / "chessreview" / "__init__.py").is_file():
                raise DownloadError("The update contains something unexpected. Nothing was changed.")
            shutil.rmtree(home / name, ignore_errors=True)
            os.replace(tmp, home / name)
            (home / "next.txt").write_text(name, encoding="utf-8")
        finally:
            archive.unlink(missing_ok=True)
            shutil.rmtree(tmp, ignore_errors=True)


def register(app: Flask, games: Optional[str] = None) -> None:
    updater = Updater()

    @app.get("/api/app")
    def api_app():
        """How the launcher recognises its own app on a port. `games`: whose games these are (DB.mark)."""
        return jsonify({"app": "chess-review", "version": __version__, "id": os.environ.get("CHESS_REVIEW_ID"), "games": games})

    @app.get("/api/update")
    def api_update():
        updater.check()
        return jsonify(updater.state())

    @app.post("/api/update/install")
    def api_update_install():
        problem = updater.start()
        return (jsonify({"error": problem}), 400) if problem else jsonify({"started": True})

    @app.post("/api/quit")
    def api_quit():
        """The app has no window of its own to close."""
        threading.Timer(0.3, os._exit, (0,)).start()
        return jsonify({"stopped": True})
