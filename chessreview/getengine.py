"""Downloading Stockfish for people who don't have it.

    python -m chessreview.getengine [--if-missing]

The files come from the official Stockfish releases on GitHub and are checked against the checksums below. The
"universal" builds pick the right code for the processor themselves, so one file runs on old and new computers.
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import tarfile
import threading
import traceback
import zipfile
from pathlib import Path
from typing import Callable, Optional

from flask import Flask, jsonify

from .download import DATA, DownloadError, download

VERSION = "sf_19"
RELEASE = f"https://github.com/official-stockfish/Stockfish/releases/download/{VERSION}"
FILES = {  # (system, processor): (file in the release, its SHA256)
    ("windows", "x86-64"): ("stockfish-windows-x86-64-universal.zip",
                            "3c8bf1f9ea66a09350a40df4f632288285ac206d99f33ab5842c408fc30b48a7"),
    ("windows", "arm64"): ("stockfish-windows-arm64-universal.zip",
                           "8372ad3f0d7276deb2c70f801f541ec7db463219fc6d9c7592864e542aa4f401"),
    ("darwin", "x86-64"): ("stockfish-macos-universal.tar.gz",
                           "a1f0e3bcc5a6927a11fe6fc8e54a779754645f3c2bae2cf13420fd1957adaa77"),
    ("darwin", "arm64"): ("stockfish-macos-universal.tar.gz",
                          "a1f0e3bcc5a6927a11fe6fc8e54a779754645f3c2bae2cf13420fd1957adaa77"),
    ("linux", "x86-64"): ("stockfish-linux-x86-64-universal.tar.gz",
                          "9defc0d4e55d49c65a6d042f3e571a39fcea499ade6dbe741b53b8c65e03611f"),
    ("linux", "arm64"): ("stockfish-linux-arm64-universal.tar.gz",
                         "fe26cfd1d9db4c8af3d21e24d9ff34cacb31c1f940085a7583da11796f2bac01"),
}
CPUS = {"x86_64": "x86-64", "amd64": "x86-64", "arm64": "arm64", "aarch64": "arm64"}
ENGINES = DATA / "engine"
KEEP = ("Copying.txt", "AUTHORS")   # the licence and the people behind it stay with it

BLOCKED = ("Windows did not let Stockfish start: its protection does not know this file. Leave the protection on. "
           "Openings and drills work without Stockfish.")
_lock = threading.Lock()
_job = {"state": "idle", "percent": None, "error": None}


def asset() -> Optional[tuple[str, str]]:
    return FILES.get((platform.system().lower(), CPUS.get(platform.machine().lower(), "")))


def installed() -> Optional[str]:
    """The Stockfish this module downloaded earlier (the newest one)."""
    hits = sorted((p for p in ENGINES.glob("sf_*/stockfish*") if p.is_file()), key=lambda p: p.stat().st_mtime)
    return str(hits[-1]) if hits else None


def status() -> dict:
    return {**_job, "possible": asset() is not None}


def check(path: Path) -> None:
    """Start it once and see that it answers."""
    try:
        out = subprocess.run([str(path)], input="uci\nquit\n", capture_output=True, text=True, timeout=60,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.TimeoutExpired) as e:
        # 4551: Smart App Control, 1260: group policy, 225: Defender
        raise DownloadError(BLOCKED if getattr(e, "winerror", None) in (4551, 1260, 225)
                            else "Stockfish was downloaded, but it does not start on this computer.") from e
    if "uciok" not in out:
        raise DownloadError("Stockfish was downloaded, but it does not start on this computer.")


def unpack(archive: Path, folder: Path) -> Path:
    """Only the program and its licence, by name: nothing in the archive can choose where it is written."""
    folder.mkdir(parents=True)
    program = None

    def save(name: str, source) -> None:
        nonlocal program
        base = name.rsplit("/", 1)[-1]
        is_program = name.count("/") == 1 and base.startswith("stockfish-")
        if source and (is_program or name.count("/") == 1 and base in KEEP):
            with source, open(folder / base, "wb") as f:
                shutil.copyfileobj(source, f)
            if is_program:
                program = folder / base

    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            for i in z.infolist():
                if not i.is_dir():
                    save(i.filename, z.open(i))
    else:
        with tarfile.open(archive) as t:
            for m in t:
                if m.isfile():
                    save(m.name, t.extractfile(m))
    if not program:
        raise DownloadError("The Stockfish download does not contain what was expected.")
    program.chmod(0o755)
    return program


def install(progress: Optional[Callable[[int, int], None]] = None) -> str:
    """Download, check and unpack Stockfish. Returns the path of the program."""
    found = asset()
    if not found:
        raise DownloadError("There is no ready-made Stockfish for this kind of computer.")
    name, sha = found
    archive, folder, tmp = ENGINES / name, ENGINES / VERSION, ENGINES / (VERSION + ".new")
    try:
        ENGINES.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(ENGINES).free < 300 << 20:
            raise DownloadError("There is not enough free disk space: Stockfish needs about 300 MB.")
        shutil.rmtree(tmp, ignore_errors=True)
        download(f"{os.environ.get('CHESS_REVIEW_ENGINE_URL', RELEASE)}/{name}", archive, sha, progress)
        program = unpack(archive, tmp)
        check(program)
        shutil.rmtree(folder, ignore_errors=True)
        os.replace(tmp, folder)
        return str(folder / program.name)
    except (OSError, tarfile.TarError, zipfile.BadZipFile) as e:
        raise DownloadError(f"Stockfish could not be saved ({e}).") from e
    finally:
        archive.unlink(missing_ok=True)
        shutil.rmtree(tmp, ignore_errors=True)


def start(on_ready: Callable[[str], None]) -> dict:
    """Install in the background; a second call while it runs changes nothing."""
    with _lock:
        if _job["state"] == "running":
            return status()
        _job.update(state="running", percent=0, error=None)

    def progress(done: int, total: int) -> None:
        _job["percent"] = min(99, 100 * done // total) if total else None

    def run() -> None:
        try:
            on_ready(install(progress))
            _job.update(state="done", percent=100)
        except DownloadError as e:
            _job.update(state="error", percent=None, error=str(e))
        except Exception:   # never leave the page waiting
            traceback.print_exc()
            _job.update(state="error", percent=None, error="Something went wrong while installing Stockfish.")
    threading.Thread(target=run, daemon=True).start()
    return status()


def register(app: Flask, on_ready: Callable[[str], None]) -> None:
    """`on_ready(path)` is called when a downloaded Stockfish works."""
    @app.post("/api/engine/install")
    def api_engine_install():
        return jsonify(start(on_ready))


def main(argv: list[str]) -> int:
    if "--if-missing" in argv:
        from .engine import find_stockfish
        try:
            print("Stockfish is already here:", installed() or find_stockfish())
            return 0
        except FileNotFoundError:
            pass
    shown = -1

    def progress(done: int, total: int) -> None:
        nonlocal shown
        pct = 100 * done // total if total else 0
        if pct // 10 > shown // 10 or shown < 0:
            shown = pct
            print(f"  {pct}%", flush=True)
    print("Downloading Stockfish, the chess engine (about 80 MB)...", flush=True)
    try:
        print("Stockfish is ready:", install(progress))
        return 0
    except DownloadError as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
