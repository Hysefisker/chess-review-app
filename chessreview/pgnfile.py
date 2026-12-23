"""Importing games from a PGN file (Lichess exports, OTB games, Chess.com downloads)."""
from __future__ import annotations

import calendar
import hashlib
import io
import re
from collections import Counter
from typing import Iterable, Optional

import chess.pgn

from .db import LICHESS_GAME
from .lichess import SPEEDS


def decode(data: bytes) -> str:
    """The text of a PGN file: UTF-8, else the Windows encoding that older programs write."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _elo(v: Optional[str]) -> Optional[int]:
    try:
        n = int(v) if v else 0
    except ValueError:
        return None
    return n if 0 < n < 10000 else None   # 0 is "no rating"; the database can't store a very long number


def _end_time(h: chess.pgn.Headers) -> Optional[int]:
    date = h.get("UTCDate") or h.get("Date") or ""
    tm = h.get("EndTime") or h.get("UTCTime") or "00:00:00"
    try:
        y, mo, d = (int(x) for x in date.split("."))
        hh, mm, ss = (int(x) for x in tm.split(" ")[0].split(":"))
        return calendar.timegm((y, mo, d, hh, mm, ss))
    except (ValueError, OverflowError):
        return None


def time_class(h: chess.pgn.Headers) -> Optional[str]:
    """bullet, blitz, rapid or daily: as Lichess names it in the event, else from the time control."""
    if "lichess.org" in h.get("Site", ""):
        for word in re.findall(r"\w+", h.get("Event", "")):
            for name, ours in SPEEDS.items():
                if word.lower() == name.lower():
                    return ours
    tc = h.get("TimeControl") or ""
    if tc.startswith("1/"):
        return "daily"
    m = re.fullmatch(r"(\d+)(?:\+(\d+))?", tc)
    if not m:
        return None
    seconds = int(m[1]) + 40 * int(m[2] or 0)   # for a game of 40 moves
    return "bullet" if seconds < 180 else "blitz" if seconds < 600 else "rapid"


def _colour(white: Optional[str], black: Optional[str], names: Iterable[str]) -> Optional[str]:
    w, b = (white or "").strip().lower(), (black or "").strip().lower()
    for name in names:
        me = name.strip().lower()
        if me and me in (w, b):
            return "white" if w == me else "black"
    return None


def main_player(games: list[dict]) -> Optional[str]:
    """The name that is in most games (more than half, and more often than anybody else), or None."""
    count: Counter = Counter()
    spelled = {}
    for g in games:
        for name in {g["white"], g["black"]} - {None, "", "?", "Anonymous", "NN"}:
            count[name.lower()] += 1
            spelled[name.lower()] = name
    top = count.most_common(2)
    if len(games) < 2 or not top or top[0][1] * 2 <= len(games) or len(top) > 1 and top[0][1] == top[1][1]:
        return None
    return spelled[top[0][0]]


def set_player(games: list[dict], names: Iterable[str]) -> None:
    """Fill in which side you played."""
    names = list(names)
    for g in games:
        g["user_color"] = _colour(g["white"], g["black"], names)


def read_pgn(text: str) -> tuple[list[dict], int]:
    """The games in the text, and how many had to be left out (variants, illegal moves)."""
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").replace("\0", "")
    text = text.encode("utf-8", "replace").decode("utf-8")   # half characters can't be stored
    stream = io.StringIO(text)
    games, skipped = [], 0
    while True:
        offset = stream.tell()
        game = chess.pgn.read_game(stream)
        if game is None:
            break
        pgn = text[offset:stream.tell()].strip()
        h = game.headers
        if game.errors or h.get("Variant", "Standard").lower() not in ("standard", "chess", "from position"):
            skipped += 1
            continue
        if game.next() is None:
            continue
        link = h.get("Link") or h.get("Site") or ""
        on_lichess = LICHESS_GAME.search(link)
        games.append({
            # a game from Lichess has the same id here as when we get it from the site
            "id": f"lichess-{on_lichess[1]}" if on_lichess else "pgn-" + hashlib.sha1(pgn.encode()).hexdigest()[:16],
            "source": "pgn",
            "url": link if link.startswith(("http://", "https://")) else None,
            "pgn": pgn,
            "white": h.get("White"),
            "black": h.get("Black"),
            "white_elo": _elo(h.get("WhiteElo")),
            "black_elo": _elo(h.get("BlackElo")),
            "result": h.get("Result"),
            "termination": h.get("Termination"),
            "time_class": time_class(h),
            "time_control": h.get("TimeControl"),
            "end_time": _end_time(h),
            "rated": None,
            "user_color": None,
            "cc_acc_white": None,
            "cc_acc_black": None,
        })
    return games, skipped


def read_pgn_games(text: str, username: Optional[str] = None) -> list[dict]:
    games, _ = read_pgn(text)
    set_player(games, [username] if username else [])
    return games


class ImportProblem(ValueError):
    """Text for the user."""


def import_pgn(db, text: str, username: Optional[str] = None) -> dict:
    """Save the games of a PGN text and work out which player is you: the given name, else a name you used before,
    else the player who is in most of the games. `text` in the answer says so when it was a guess."""
    if not text.strip().strip("\ufeff"):
        raise ImportProblem("That file is empty.")
    games, skipped = read_pgn(text)
    if not games:
        raise ImportProblem("No normal chess games in that file. It may hold only variants, or moves we can't read."
                            if skipped else "No chess games found in that file. It should be a PGN file (it ends in .pgn).")
    username = (username or "").strip()
    saved = [n for n in map(db.get_setting, ("username", "username:lichess", "username:pgn")) if n]
    set_player(games, [username, *saved])
    note, you, sure = [], None, False
    if any(g["user_color"] for g in games):
        first = next(g for g in games if g["user_color"])
        you = first[first["user_color"]]
        sure = any(g["user_color"] and (g[g["user_color"]] or "").strip().lower() == username.lower() for g in games)
        if sure:
            db.set_setting("username:pgn", username)
    elif you := main_player(games):
        set_player(games, [you])
        db.set_setting("username:pgn", you)
        note.append((f"No game has the name {username}. " if username else "")
                    + f"We think you are {you}, who is in most of these games. If not, import the file again with your name.")
    else:
        note.append((f"No game has the name {username}. " if username else "We don't know which player is you. ")
                    + "Import the file again with your name as it is in the file, to see your own mistakes.")
    if skipped:
        note.append(f"{skipped} game{'s' if skipped != 1 else ''} left out (a variant, or moves we can't read).")
    return {"found": len(games), "new": db.upsert_games(games, recolor=sure), "skipped": skipped, "you": you, "text": " ".join(note) or None}
