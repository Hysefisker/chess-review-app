"""Locating and opening Stockfish.

On Windows, Smart App Control or a virus scanner can stop a Stockfish that is there from starting. So "is it there"
(`find_stockfish`) and "does it start" (`EngineCheck`) are two questions."""
from __future__ import annotations

import asyncio
import contextlib
import glob
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Iterator, Optional

import chess.engine

from .download import DATA

COMMON_PATHS = [
    "/opt/homebrew/bin/stockfish",   # macOS (Apple silicon, Homebrew)
    "/usr/local/bin/stockfish",      # macOS (Intel, Homebrew) / manual installs
    "/usr/games/stockfish",          # Debian / Ubuntu apt package
    "/usr/bin/stockfish",
]


def _find_windows_install() -> Optional[str]:
    """`winget install Stockfish.Stockfish` unpacks into WinGet\\Packages, and its
    command alias in WinGet\\Links is often missing (it needs symlink rights)."""
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return None
    for root in (os.path.join(local, "Microsoft", "WinGet", "Links"),
                 os.path.join(local, "Microsoft", "WinGet", "Packages")):
        hits = sorted(glob.glob(os.path.join(root, "**", "stockfish*.exe"), recursive=True))
        if hits:
            return hits[-1]
    return None


def _unpacked(folder: Path) -> list[str]:
    """Stockfish programs somewhere under a folder, newest first (not the archive, network or notes next to them)."""
    skip = {".zip", ".tar", ".gz", ".tgz", ".txt", ".md", ".json", ".part", ".tmp", ".nnue", ".bat", ".sh", ".py", ".cff"}
    found = []
    for path in folder.glob("**/stockfish*"):
        if path.suffix.lower() in skip or not path.is_file():
            continue
        if path.suffix.lower() == ".exe" if os.name == "nt" else os.access(path, os.X_OK):
            found.append(path)
    return [str(p) for p in sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)]


def candidates(explicit: Optional[str] = None) -> list[str]:
    """Every Stockfish on this computer, the one to use first. One that you name yourself has to be there."""
    if explicit:
        return [explicit] if os.path.isfile(explicit) else []
    named = os.environ.get("CHESS_REVIEW_STOCKFISH")
    if named and not os.path.isfile(named):
        return []
    found = [named, *_unpacked(DATA / "engine")]   # the last: downloaded in the app (getengine.py)
    # comes with the Windows download: next to this version of the app, or in the folder of the launcher
    for folder in (Path(__file__).resolve().parent.parent, os.environ.get("CHESS_REVIEW_ROOT")):
        found += _unpacked(Path(folder) / "engine") if folder else []
    found += [shutil.which("stockfish"), shutil.which("stockfish.exe"), *COMMON_PATHS, _find_windows_install()]
    return list(dict.fromkeys(p for p in found if p and os.path.isfile(p)))


def find_stockfish(explicit: Optional[str] = None) -> str:
    found = candidates(explicit)
    if found:
        return found[0]
    named = explicit or os.environ.get("CHESS_REVIEW_STOCKFISH")
    if named:
        raise FileNotFoundError(f"Stockfish not found at {named}")
    raise FileNotFoundError(
        "Could not find Stockfish. Install it (e.g. `brew install stockfish`, "
        "`sudo apt install stockfish`, or download from stockfishchess.org) and either "
        "put it on your PATH, set CHESS_REVIEW_STOCKFISH, or pass --engine /path/to/stockfish."
    )


# ---------------------------------------------------------------- when it doesn't start

STILL = "Openings and drills work without it."
MISSING = f"Stockfish, the free chess engine that looks for mistakes, is not on this computer yet. {STILL}"
BLOCKED_WINDOWS = ("Windows did not let Stockfish start: its protection does not know this copy. Leave the protection on. "
                   f"{STILL} To analyse games, download the official Stockfish here in the app.")
BLOCKED = f"This computer did not let Stockfish start. {STILL} To analyse games, download the official Stockfish here in the app."
WRONG_CPU = ("This Stockfish does not fit the processor of this computer. "
             f"{STILL} To analyse games, download one that fits here in the app.")
DIES = (f"Stockfish is there, but it stopped right after it started. {STILL} "
        "To analyse games, download the official Stockfish here in the app.")
# access denied, virus found (2), blocked by group policy, blocked by Smart App Control / application control (2)
BLOCKED_CODES = {5, 225, 226, 1260, 4551, 4556}
WRONG_CPU_CODES = {-4, 0xC000001D, 0xC000001D - (1 << 32)}   # killed for an instruction the processor doesn't have
STOPPED = "Stockfish stopped in the middle of this game. Try it again."


class EngineProblem(RuntimeError):
    """Stockfish doesn't start. `problem` is "missing" or "blocked", the text is for the user."""

    def __init__(self, problem: str, text: str):
        super().__init__(problem, text)
        self.problem, self.text = problem, text

    def __str__(self) -> str:
        return self.text


def explain(e: BaseException) -> EngineProblem:
    """Why an attempt to start Stockfish failed."""
    if isinstance(e, EngineProblem):
        return e
    if isinstance(e, FileNotFoundError):
        return EngineProblem("missing", MISSING)
    if isinstance(e, PermissionError) or getattr(e, "winerror", None) in BLOCKED_CODES:
        return EngineProblem("blocked", BLOCKED_WINDOWS if sys.platform == "win32" else BLOCKED)
    code = re.search(r"exit code: (-?\d+)", str(e))
    if code and int(code[1]) in WRONG_CPU_CODES or getattr(e, "winerror", None) in (193, 216):
        return EngineProblem("blocked", WRONG_CPU)
    return EngineProblem("blocked", DIES)


# what python-chess raises when the program is not there, dies or no longer answers
ENGINE_ERRORS = (OSError, chess.engine.EngineError, asyncio.TimeoutError)


def _start(path: str) -> chess.engine.SimpleEngine:
    # no black window when the app itself runs without one
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    # the first start can take long: the virus scanner reads the whole file
    return chess.engine.SimpleEngine.popen_uci(path, timeout=30, **flags)


def _started(path: Optional[str]) -> chess.engine.SimpleEngine:
    try:
        return _start(find_stockfish(path))
    except ENGINE_ERRORS as e:
        raise explain(e) from e


def _stop(engine: chess.engine.SimpleEngine) -> None:
    try:
        engine.quit()
    except ENGINE_ERRORS:   # it is gone already, or hangs
        engine.close()


def _low_priority(engine: chess.engine.SimpleEngine) -> None:
    """Let everything else on the computer go first, so it stays usable while games are analysed."""
    pid = engine.transport.get_pid()
    try:
        if sys.platform == "win32":
            import ctypes
            kernel = ctypes.windll.kernel32
            kernel.OpenProcess.restype = ctypes.c_void_p
            handle = kernel.OpenProcess(0x0200, False, pid)               # PROCESS_SET_INFORMATION
            if handle:
                kernel.SetPriorityClass(ctypes.c_void_p(handle), 0x4000)  # BELOW_NORMAL_PRIORITY_CLASS
                kernel.CloseHandle(ctypes.c_void_p(handle))
        else:
            # Linux keeps a priority per thread, and Stockfish has several already
            tasks = f"/proc/{pid}/task"
            for tid in os.listdir(tasks) if os.path.isdir(tasks) else [pid]:
                os.setpriority(os.PRIO_PROCESS, int(tid), 10)
    except Exception:   # only a courtesy: the analysis works without it
        pass


class EngineCheck:
    """Which Stockfish works here, if any. Starts one to find out, and remembers the answer until the files change:
    starting a blocked program again and again makes Windows complain again and again.

    `on_path(path)` is called when another Stockfish is the one to use."""

    LOOK = 5         # look for new files at most every few seconds
    AGAIN = 15       # and when you press a button, try a blocked one again after this long

    def __init__(self, explicit: Optional[str] = None, on_path: Callable[[str], None] = lambda path: None):
        self.explicit, self.on_path, self.lock = explicit, on_path, threading.Lock()
        self.path: Optional[str] = None
        self.name: Optional[str] = None
        self.problem: Optional[EngineProblem] = None
        self.files, self.looked, self.tried = None, -1e9, -1e9

    def use(self, path: str) -> None:
        """Another Stockfish was installed while the app runs."""
        with self.lock:
            self.explicit, self.files, self.looked = path, None, -1e9
        self.check()

    def check(self, again: bool = False) -> Optional[EngineProblem]:
        """None if there is a Stockfish that works. `again`: you pressed a button, so a blocked one is worth another try."""
        with self.lock:
            now = time.monotonic()
            retry = again and self.problem is not None and now - self.tried > self.AGAIN
            if now - self.looked < self.LOOK and not retry and not (again and self.problem and self.problem.problem == "missing"):
                return self.problem
            paths = candidates(self.explicit)
            files = [(p, os.stat(p).st_mtime, os.stat(p).st_size) for p in paths if os.path.exists(p)]
            self.looked = now
            if files == self.files and not retry:
                return self.problem
            self.files, self.tried, self.problem, self.name = files, now, None, None
            for path in paths:
                try:
                    engine = _start(path)
                except ENGINE_ERRORS as e:
                    self.problem = self.problem or explain(e)
                    continue
                self.name, self.problem = engine.id.get("name", "Stockfish"), None
                _stop(engine)
                if path != self.path:
                    self.path = path
                    self.on_path(path)
                break
            else:
                self.path = None
                self.problem = self.problem or explain(FileNotFoundError())
            self.tried = self.looked = time.monotonic()
            return self.problem


@contextlib.contextmanager
def open_engine(path: Optional[str] = None, threads: int = 1, hash_mb: int = 128) -> Iterator[chess.engine.SimpleEngine]:
    """A Stockfish for a longer analysis, behind everything else that runs. Raises EngineProblem if it doesn't start."""
    engine = _started(path)
    try:
        _low_priority(engine)
        engine.configure({"Threads": threads, "Hash": hash_mb})
        yield engine
    finally:
        _stop(engine)


def open_shared(path: Optional[str] = None, engine_threads: int = 2, hash_mb: int = 64) -> chess.engine.SimpleEngine:
    """A Stockfish that stays open while the app runs, and is closed when the program ends.

    python-chess runs the engine in a worker that Python waits for on exit, so without this Ctrl+C would hang."""
    engine = _started(path)
    engine.configure({"Threads": engine_threads, "Hash": hash_mb})

    def close_after_main():
        threading.main_thread().join()
        engine.close()
    threading.Thread(target=close_after_main, daemon=True).start()
    return engine
