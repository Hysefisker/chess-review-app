"""Fetching your games from Chess.com's public API (no login needed).

API docs: https://www.chess.com/news/view/published-data-api
"""
from __future__ import annotations

import http.client
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Iterator, Optional

API = "https://api.chess.com/pub"
# Chess.com asks API clients to identify themselves. Set CHESS_REVIEW_USER_AGENT
# to something including your contact info if you like; this default is generic.
DEFAULT_UA = "personal-chess-review/1.0 (single-user analysis tool)"


class FetchError(RuntimeError):
    """A site did not give us the games. The text is for the user; `code` is the HTTP status our own page gets."""

    def __init__(self, text: str, code: int = 502):
        super().__init__(text)
        self.code = code


class ChessComError(FetchError):
    pass


def user_agent() -> str:
    return os.environ.get("CHESS_REVIEW_USER_AGENT", DEFAULT_UA)


def clean_name(text: str) -> str:
    """'@alice', ' alice ' or the address of her profile -> 'alice'."""
    text = text.strip().rstrip("/").split("?")[0]
    if re.search(r"(chess\.com|lichess\.org)/", text, re.IGNORECASE):
        text = text.rsplit("/", 1)[-1]
    return text.lstrip("@").strip()


def unreachable(site: str, e: Exception) -> str:
    if isinstance(getattr(e, "reason", e), ssl.SSLError):
        return (f"No safe connection to {site}. A security program or the network may be in the way, "
                "or the clock of this computer is wrong.")
    return f"Could not reach {site}. Check your internet connection and try again."


def _get_json(url: str, retries: int = 2) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": user_agent(), "Accept": "application/json"})
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                raise ChessComError("Chess.com does not know this.", 404) from e
            if (e.code == 429 or e.code >= 500) and attempt < retries:
                time.sleep(2 ** attempt * 2)
                continue
            if e.code == 429:
                raise ChessComError("Chess.com asks us to slow down. Wait a minute and try again.", 429) from e
            raise ChessComError(f"Chess.com has a problem right now (HTTP {e.code}). Try again later.") from e
        except (OSError, http.client.HTTPException, ValueError) as e:  # offline, cut off, or not the answer we asked for
            if attempt < retries:
                time.sleep(attempt + 1)
                continue
            raise ChessComError(unreachable("Chess.com", e)) from e
    raise ChessComError("Could not reach Chess.com.")


def list_archives(username: str) -> list[str]:
    try:
        return _get_json(f"{API}/player/{urllib.parse.quote(username.lower(), safe='')}/games/archives").get("archives", [])
    except ChessComError as e:
        if e.code == 404:
            raise ChessComError(f"There is no player called {username} on Chess.com. Check the spelling.", 404) from e
        raise


def normalize(raw: dict, username: str) -> Optional[dict]:
    """Chess.com game JSON -> our game record. Returns None for variants / unfinished games."""
    if raw.get("rules", "chess") != "chess" or not raw.get("pgn"):
        return None
    white, black = raw.get("white", {}), raw.get("black", {})
    me = username.lower()
    user_color = "white" if white.get("username", "").lower() == me else (
        "black" if black.get("username", "").lower() == me else None)
    result = "1/2-1/2"
    if white.get("result") == "win":
        result = "1-0"
    elif black.get("result") == "win":
        result = "0-1"
    acc = raw.get("accuracies") or {}
    return {
        "id": raw.get("uuid") or raw["url"].rstrip("/").split("/")[-1],
        "source": "chess.com",
        "url": raw.get("url"),
        "pgn": raw["pgn"],
        "white": white.get("username"),
        "black": black.get("username"),
        "white_elo": white.get("rating"),
        "black_elo": black.get("rating"),
        "result": result,
        "termination": white.get("result") if result != "1-0" else black.get("result"),
        "time_class": raw.get("time_class"),
        "time_control": raw.get("time_control"),
        "end_time": raw.get("end_time"),
        "rated": 1 if raw.get("rated") else 0,
        "user_color": user_color,
        "cc_acc_white": acc.get("white"),
        "cc_acc_black": acc.get("black"),
    }


def batches(username: str, months: Optional[int] = 3) -> Iterator[list[dict]]:
    """The games of the last `months` monthly archives (None = all of them), one month at a time, newest first."""
    archives = list_archives(username)
    if months is not None:
        archives = archives[-months:]
    for url in reversed(archives):
        try:
            raws = _get_json(url).get("games", [])
        except ChessComError as e:
            if e.code == 404:   # a month that is listed and gone
                continue
            raise
        yield [rec for raw in raws if (rec := normalize(raw, username))]


def fetch_games(username: str, months: Optional[int] = 3) -> list[dict]:
    """Those games in one list, oldest month first."""
    return [g for month in reversed(list(batches(username, months))) for g in month]
