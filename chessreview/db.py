"""SQLite storage for games and reviews."""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Optional

DEFAULT_DB = os.environ.get("CHESS_REVIEW_DB", str(Path.home() / ".chess-review" / "review.db"))

GAME_FIELDS = ["id", "source", "url", "pgn", "white", "black", "white_elo", "black_elo", "result",
               "termination", "time_class", "time_control", "end_time", "rated", "user_color",
               "cc_acc_white", "cc_acc_black"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS games (
    id TEXT PRIMARY KEY,
    source TEXT, url TEXT, pgn TEXT NOT NULL,
    white TEXT, black TEXT, white_elo INTEGER, black_elo INTEGER,
    result TEXT, termination TEXT, time_class TEXT, time_control TEXT,
    end_time INTEGER, rated INTEGER, user_color TEXT,
    cc_acc_white REAL, cc_acc_black REAL,
    imported_at INTEGER
);
CREATE TABLE IF NOT EXISTS reviews (
    game_id TEXT PRIMARY KEY REFERENCES games(id) ON DELETE CASCADE,
    engine TEXT, depth INTEGER, created_at INTEGER,
    accuracy_white REAL, accuracy_black REAL,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
CREATE INDEX IF NOT EXISTS games_end_time ON games(end_time);
"""


# a game's id has 8 characters, or 12 in the address a player sees; some other pages have 8 letters too
LICHESS_GAME = re.compile(r"lichess\.org/(?:game/)?(?!analysis|training|practice)([A-Za-z0-9]{8})(?:[A-Za-z0-9]{4})?(?![A-Za-z0-9])")
CHESSCOM_GAME = re.compile(r"chess\.com/(?:[a-z]+/)*(?:live|daily)/(?:[a-z]+/)*(\d+)")


def game_key(url: Optional[str]) -> Optional[str]:
    """The same for one game however we got it: from the site, or from a PGN file that has its address."""
    m = LICHESS_GAME.search(url or "") or CHESSCOM_GAME.search(url or "")
    return m[1] if m else None


class DB:
    def __init__(self, path: str = DEFAULT_DB):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as c:
            c.executescript(SCHEMA)

    def mark(self) -> str:
        """Tells one collection of games from another, without saying where it is."""
        return hashlib.sha256(os.path.realpath(self.path).encode("utf-8", "surrogatepass")).hexdigest()[:16]

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    # ---- settings
    def get_setting(self, key: str) -> Optional[str]:
        with self.connect() as c:
            row = c.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else None

    def set_setting(self, key: str, value: str) -> None:
        with self.connect() as c:
            c.execute("INSERT INTO settings(key, value) VALUES(?, ?) "
                      "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))

    # ---- games
    def upsert_games(self, games: list[dict], recolor: bool = False) -> int:
        """Insert new games (existing ones keep their data). Returns how many were new.

        A game that was there without your colour gets it. With `recolor` also one that had the other colour:
        we guessed who you are, and now you told us."""
        cols = GAME_FIELDS + ["imported_at"]
        sql = (f"INSERT INTO games({', '.join(cols)}) VALUES({', '.join('?' * len(cols))}) "
               "ON CONFLICT(id) DO NOTHING")
        now = int(time.time())
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")   # two tabs may do this at once
            known = {k: r["id"] for r in c.execute("SELECT id, url FROM games WHERE url IS NOT NULL")
                     if (k := game_key(r["url"]))}
            games = [{**g, "id": known.get(game_key(g.get("url")), g["id"])} for g in games]
            before = c.total_changes
            c.executemany(sql, [[g.get(f) for f in GAME_FIELDS] + [now] for g in games])
            new = c.total_changes - before
            mine = [(g["user_color"], g["id"]) for g in games if g.get("user_color")]
            for color, gid in mine:
                if c.execute("UPDATE games SET user_color = ?, imported_at = MAX(imported_at + 1, ?) WHERE id = ? AND "
                             + ("user_color IS NOT ?" if recolor else "user_color IS NULL AND ? IS NOT NULL"),
                             (color, now, gid, color)).rowcount:
                    # what we worked out from the review depends on your colour, and is redone when the review is newer
                    c.execute("UPDATE reviews SET created_at = MAX(created_at + 1, ?) WHERE game_id = ?", (now, gid))
        return new

    def list_games(self) -> list[dict]:
        with self.connect() as c:
            rows = c.execute(
                "SELECT g.*, r.accuracy_white, r.accuracy_black, r.depth AS review_depth, "
                "r.game_id IS NOT NULL AS reviewed "
                "FROM games g LEFT JOIN reviews r ON r.game_id = g.id "
                "ORDER BY g.end_time DESC, g.imported_at DESC").fetchall()
        return [_strip_pgn(dict(r)) for r in rows]

    def get_game(self, game_id: str) -> Optional[dict]:
        with self.connect() as c:
            row = c.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
        return dict(row) if row else None

    def unreviewed_ids(self) -> list[str]:
        with self.connect() as c:
            rows = c.execute("SELECT g.id FROM games g LEFT JOIN reviews r ON r.game_id = g.id "
                             "WHERE r.game_id IS NULL ORDER BY g.end_time DESC").fetchall()
        return [r["id"] for r in rows]

    def counts(self) -> dict:
        with self.connect() as c:
            n, reviewed = c.execute("SELECT (SELECT COUNT(*) FROM games), (SELECT COUNT(*) FROM reviews)").fetchone()
        return {"games": n, "reviewed": reviewed, "unreviewed": n - reviewed}

    def reviewed_ids(self) -> list[str]:
        with self.connect() as c:
            rows = c.execute("SELECT r.game_id FROM reviews r JOIN games g ON g.id = r.game_id "
                             "ORDER BY g.end_time DESC").fetchall()
        return [r["game_id"] for r in rows]

    # ---- reviews
    def save_review(self, game_id: str, review: dict) -> None:
        s = review["summary"]
        with self.connect() as c:
            c.execute(
                "INSERT INTO reviews(game_id, engine, depth, created_at, accuracy_white, accuracy_black, data) "
                "VALUES(?, ?, ?, ?, ?, ?, ?) ON CONFLICT(game_id) DO UPDATE SET "
                "engine = excluded.engine, depth = excluded.depth, created_at = excluded.created_at, "
                "accuracy_white = excluded.accuracy_white, accuracy_black = excluded.accuracy_black, "
                "data = excluded.data",
                (game_id, review.get("engine"), review.get("depth"), int(time.time()),
                 s["white"]["accuracy"], s["black"]["accuracy"], json.dumps(review)))

    def get_review(self, game_id: str) -> Optional[dict]:
        with self.connect() as c:
            row = c.execute("SELECT data FROM reviews WHERE game_id = ?", (game_id,)).fetchone()
        return json.loads(row["data"]) if row else None


def _strip_pgn(d: dict) -> dict:
    d.pop("pgn", None)
    return d
