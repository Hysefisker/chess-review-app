"""Getting games for the page: one job at a time, saved while they come in, so nothing is lost when it stops halfway."""
from __future__ import annotations

import threading
import traceback
from typing import Optional

from . import chesscom, course, lichess
from .chesscom import FetchError

SITES = {"chess.com": ("Chess.com", chesscom, "username"), "lichess": ("Lichess", lichess, "username:lichess")}


def usernames(db) -> dict[str, Optional[str]]:
    """Your names, from the last time you got games."""
    return {source: db.get_setting(key) or None for source, (_, _, key) in SITES.items()}


class Fetcher:
    def __init__(self, db):
        self.db, self.lock = db, threading.Lock()
        self.job: Optional[dict] = None

    def start(self, source: str, username: str, months: Optional[int]) -> dict:
        """Begin, or join the same job when another tab began it."""
        what = (source, username.lower(), months)
        with self.lock:
            old = self.job
            if old and old["running"]:
                if old["what"] == what:
                    return old
                raise FetchError(f"Still getting the games of {old['username']} from {SITES[old['source']][0]}. "
                                 "Wait until that is done.", 409)
            job = self.job = {"what": what, "source": source, "username": username, "running": True, "found": 0, "new": 0,
                              "error": None, "finished": threading.Event()}
        threading.Thread(target=self._run, args=(job, months), daemon=True).start()
        return job

    def _run(self, job: dict, months: Optional[int]) -> None:
        name, site, key = SITES[job["source"]]
        try:
            for games in site.batches(job["username"], months):
                job["new"] += self.db.upsert_games(games)
                job["found"] += len(games)
                course.read_openings(self.db)   # so the first list of games needn't wait for it
            self.db.set_setting(key, job["username"])
        except FetchError as e:
            if job["found"]:   # the name is right, only the connection broke
                self.db.set_setting(key, job["username"])
                e = FetchError(f"{e} The {job['found']} games that came in are saved.", e.code)
            job["error"] = e
        except Exception:
            traceback.print_exc()
            job["error"] = FetchError(f"Something went wrong with the games from {name}. Try again.", 500)
        finally:
            job["running"] = False
            job["finished"].set()

    def status(self) -> Optional[dict]:
        job = self.job
        return {k: job[k] for k in ("source", "username", "running", "found", "new")} if job else None
