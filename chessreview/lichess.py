"""Fetching your games from Lichess (no login needed).

API docs: https://lichess.org/api#tag/Games/operation/apiGamesUser
Lichess sends one game a line, newest first, about 25 games a second.
"""
from __future__ import annotations

import http.client
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Iterator, Optional

from .chesscom import FetchError, unreachable, user_agent

API = "https://lichess.org/api"
# their speeds -> ours, which are the ones of Chess.com
SPEEDS = {"ultraBullet": "bullet", "bullet": "bullet", "blitz": "blitz", "rapid": "rapid", "classical": "rapid",
          "correspondence": "daily"}
# their endings -> the words Chess.com uses, which the rest of the app knows
ENDINGS = {"mate": "checkmated", "resign": "resigned", "outoftime": "timeout", "timeout": "abandoned", "stalemate": "stalemate",
           "draw": "draw", "insufficientMaterialClaim": "insufficient", "cheat": "cheat"}
FIRST = 1356998400070   # the earliest `since` the API accepts
MONTH = 30.44 * 86400
BATCH = 100


class LichessError(FetchError):
    pass


def _name(player: dict) -> Optional[str]:
    if "aiLevel" in player:
        return f"Stockfish level {player['aiLevel']}"
    return (player.get("user") or {}).get("name") or player.get("name") or "Anonymous"


def normalize(raw: dict, username: str) -> Optional[dict]:
    """Lichess game JSON -> our game record. Returns None for variants, and for games without moves or without an end."""
    status, pgn = raw.get("status"), raw.get("pgn")
    if raw.get("variant") != "standard" or not pgn or not raw.get("moves") or raw.get("initialFen"):
        return None
    if status in ("created", "started", "aborted", "noStart"):
        return None
    winner = raw.get("winner")
    if status == "unknownFinish" and not winner:
        return None
    players = raw.get("players") or {}
    white, black = players.get("white") or {}, players.get("black") or {}
    me = username.lower()
    user_color = next((c for c, p in (("white", white), ("black", black))
                       if ((p.get("user") or {}).get("name") or "").lower() == me), None)
    clock, days = raw.get("clock"), raw.get("daysPerTurn")
    ending = ENDINGS.get(status, status)
    if ending == "timeout" and not winner:   # out of time, but the opponent could not mate
        ending = "timevsinsufficient"
    return {
        "id": f"lichess-{raw['id']}",
        "source": "lichess",
        "url": f"https://lichess.org/{raw['id']}",
        "pgn": pgn.strip(),
        "white": _name(white),
        "black": _name(black),
        "white_elo": white.get("rating"),
        "black_elo": black.get("rating"),
        "result": {"white": "1-0", "black": "0-1"}.get(winner, "1/2-1/2"),
        "termination": ending,
        "time_class": SPEEDS.get(raw.get("speed")),
        "time_control": f"{clock['initial']}+{clock['increment']}" if clock else f"1/{days * 86400}" if days else None,
        "end_time": (raw.get("lastMoveAt") or raw.get("createdAt") or 0) // 1000 or None,
        "rated": 1 if raw.get("rated") else 0,
        "user_color": user_color,
        "cc_acc_white": None,
        "cc_acc_black": None,
    }


def _open(username: str, months: Optional[int]):
    query = {"pgnInJson": "true", "clocks": "true", "opening": "true", "perfType": ",".join(SPEEDS)}
    if months is not None:
        query["since"] = max(FIRST, int((time.time() - months * MONTH) * 1000))
    url = f"{API}/games/user/{urllib.parse.quote(username, safe='')}?{urllib.parse.urlencode(query)}"
    req = urllib.request.Request(url, headers={"User-Agent": user_agent(), "Accept": "application/x-ndjson"})
    return urllib.request.urlopen(req, timeout=60)


def _lines(resp) -> Iterator[bytes]:
    """The lines as they come in. (`for line in resp` takes a connection that broke for the end of the answer.)"""
    rest = b""
    while data := resp.read1(1 << 16):
        *lines, rest = (rest + data).split(b"\n")
        yield from lines
    if resp.length:
        raise http.client.IncompleteRead(b"", resp.length)
    yield rest


def batches(username: str, months: Optional[int] = 3) -> Iterator[list[dict]]:
    """The games of the last `months` months (None = all of them), newest first, a hundred at a time as they come in."""
    unknown = f"There is no player called {username} on Lichess. Check the spelling."
    if not re.fullmatch(r"[\w-]{2,30}", username, re.ASCII):
        raise LichessError(unknown, 404)
    games = []
    try:
        with _open(username, months) as resp:
            for line in _lines(resp):
                if not line.strip():
                    continue
                raw = json.loads(line)
                if "error" in raw:
                    raise LichessError(f"Lichess says: {str(raw['error'])[:200]}")
                if rec := normalize(raw, username):
                    games.append(rec)
                if len(games) >= BATCH:
                    yield games
                    games = []
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise LichessError(unknown, 404) from e
        if e.code == 429:
            raise LichessError("Lichess asks us to slow down. Wait a minute and try again.", 429) from e
        raise LichessError(f"Lichess has a problem right now (HTTP {e.code}). Try again later.") from e
    except (OSError, http.client.HTTPException, ValueError) as e:
        if games:
            yield games   # keep what came in before the line broke
        raise LichessError(unreachable("Lichess", e)) from e
    if games:
        yield games


def fetch_games(username: str, months: Optional[int] = 3) -> list[dict]:
    return [g for batch in batches(username, months) for g in batch]
