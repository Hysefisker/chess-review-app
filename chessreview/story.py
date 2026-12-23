"""A game in plain words: its turning points and one sentence that says what happened.

Everything comes from the review: the engine lines, the motifs tactics.py found on them, and the
clock. A turning point is a move of yours that cost at least DROP of your winning chances.
Course moves of an opening you are learning never count.
"""
from __future__ import annotations

import json
import re
from typing import Optional

from . import modes

VERSION = 3          # bump when the wording or rules change: cached stories are rebuilt
DROP = 15.0          # winning chances (points out of 100) a move must cost to be a turning point
SMALL_DROP = 10.0    # used when a game has none that big
MAX_POINTS = 5

SCHEMA = """
CREATE TABLE IF NOT EXISTS game_story (
    game_id TEXT PRIMARY KEY REFERENCES games(id) ON DELETE CASCADE,
    version INTEGER, review_at INTEGER, data TEXT NOT NULL
);
"""

_PIECE = r"the (pawn|knight|bishop|rook|queen)(?: on ([a-h][1-8]))?"
TACTIC = {"pin": "a pin", "skewer": "a skewer", "discovered": "a discovered attack", "sacrifice": "a strong sacrifice",
          "mate-threat": "a mating attack", "back-rank": "a back-rank attack", "trapped": "a trapped piece",
          "fork": "a fork", "free-capture": "free material"}


def _strip(text: str) -> str:
    return re.sub(r"^(Refutation|Missed|Found): ", "", text)


def _and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def _pieces(text: str) -> list[str]:
    return re.findall(r"the (king|pawn|knight|bishop|rook|queen)\b", text)


def _hung(text: str) -> Optional[str]:
    """The piece a "hanging" note is about."""
    for pat in (rf"but {_PIECE} is", rf"puts {_PIECE} where", rf"^Leaves {_PIECE}", rf"^The (\w+)(?: on (\w\d))? was already"):
        if m := re.search(pat, text):
            return m.group(1)
    return None


def _motif(p: dict) -> Optional[dict]:
    """The tactic that explains a bad move best: the earliest in its line, what it allowed before what it missed."""
    found = [m for m in p.get("motifs") or [] if m["side"] in ("allowed", "missed") and m.get("ply", 0) <= 2]
    return min(found, key=lambda m: (m.get("ply", 0), m["side"] != "allowed", m["tag"] == "discovered"), default=None)


def _title(p: dict, opponent: str) -> str:
    """What the move did, to follow "You were winning, but" or stand on its own."""
    san, notes = p["san"], " ".join(p["notes"])
    if m := re.search(r"Allows a forced mate in (\d+)", notes):
        return f"{san} allowed mate in {m.group(1)}"
    if m := re.search(r"Missed a forced mate in (\d+)", notes):
        return f"you missed mate in {m.group(1)}"
    m = _motif(p)
    if m:
        text = _strip(m["text"])
        if m["side"] == "allowed":
            if m["tag"] == "hanging" and (piece := _hung(text)):
                return f"{san} cost a pawn" if piece == "pawn" else f"{san} gave the {piece} away"
            if m["tag"] == "fork":
                hit = _pieces(text.split("forks", 1)[-1].split(", winning")[0])
                return f"{san} let {opponent} fork your {_and(hit)}" if hit else f"{san} allowed a fork"
            if m["tag"] == "free-capture" and (hit := _pieces(text)):
                return f"{san} cost a pawn" if hit[0] == "pawn" else f"{san} lost the {hit[0]}"
            if m["tag"] == "trapped" and (hit := _pieces(text)):
                return f"{san} got your {hit[0]} trapped"
            return f"{san} allowed {TACTIC.get(m['tag'], 'a tactic')}"
        if m["tag"] == "fork":
            return "you missed a winning fork" if "winning" in text else "you missed a fork"
        if m["tag"] == "free-capture" and (hit := _pieces(text)):
            return f"you could have won a {hit[0]}"
        if m["tag"] == "trapped" and (hit := _pieces(text)):
            return f"you could have trapped a {hit[0]}"
        return f"you missed {TACTIC.get(m['tag'], 'a tactic')}"
    if p["win_after"] >= 60:
        return f"{san} let part of your lead slip"
    if p["win_before"] >= 60:
        return f"{san} gave your lead away"
    if p["win_before"] >= 40:
        return f"{san} put you on the back foot"
    return f"{san} made a hard position worse"


def _cap(s: str) -> str:
    # a sentence that begins with a move keeps the move as it is written (e4, not E4)
    return s[0].upper() + s[1:] if s.startswith("you ") else s


def _plain(text: str) -> str:
    text = text.replace("a few moves into the refutation, ", "a few moves later, ").replace(
        " a few moves into the refutation", " a few moves later")
    return re.sub(r" \(not after [^)]*\)", "", text).replace("Development: a", "A").replace("King attack: a", "A")


def _wrong(p: dict) -> str:
    for n in p["notes"]:
        if n.startswith("Allows a forced mate"):
            return n
    allowed = [m for m in p.get("motifs") or [] if m["side"] == "allowed" and m.get("ply", 0) <= 2]
    if allowed:
        m = min(allowed, key=lambda m: m.get("ply", 0))
        text = _strip(m["text"])
        if m["tag"] in ("fork", "skewer", "free-capture", "pin", "trapped"):
            text = re.sub(r"\bthe (king|pawn|knight|bishop|rook|queen)\b", r"your \1", text)
        return text
    for n in p["notes"]:
        if n.startswith("In the engine's main lines you end up"):
            first = n.split(". The evaluation")[0].rstrip(".")
            return first.replace("In the engine's main lines you end up", "A few moves later you are") + "."
    facts = [f for f in p.get("positional") or [] if f["side"] == "allowed"]
    if facts:
        return _plain(facts[0]["text"])
    if p.get("reply"):
        return f"{p['reply']['san']} is the strong answer. It takes a few moves to show: play it through."
    return "It gives up much of what you had."


def _better(p: dict) -> str:
    best = p["best"]["san"]
    for n in p["notes"]:
        if m := re.search(r"Missed a forced mate in (\d+)", n):
            return f"It forces mate in {m.group(1)}."
    for m in p.get("motifs") or []:
        if m["side"] == "missed" and m.get("ply", 0) == 0:
            text = _strip(m["text"])
            if text.startswith(best + " "):
                return "It" + text[len(best):]
    return f"It keeps your winning chances at {round(p['win_before'])}%."


def turning_points(review: dict, meta: dict) -> list[dict]:
    """Your costliest moves, in the order you played them. Run modes.derive on the review first."""
    me = meta.get("user_color")
    if me not in ("white", "black"):
        return []
    opponent = "Black" if me == "white" else "White"
    mine = [(i, p) for i, p in enumerate(review["plies"]) if p["color"] == me and p["classification"] != "course"
            and p.get("played_rank") != 0]
    for limit in (DROP, SMALL_DROP):
        hits = [(i, p) for i, p in mine if p["win_before"] - p["win_after"] >= limit]
        if hits:
            break
    hits = sorted(hits, key=lambda x: x[1]["win_after"] - x[1]["win_before"])[:MAX_POINTS]
    out = []
    for i, p in sorted(hits, key=lambda x: x[0]):
        what = _title(p, opponent)
        lead = "You were winning, but " if p["win_before"] >= 80 else "You were ahead, but " if p["win_before"] >= 60 else ""
        m = _motif(p)
        out.append({"index": i, "san": p["san"], "uci": p["uci"], "number": p["move_number"], "color": p["color"],
                    "short": _cap(what), "title": lead + what if lead else _cap(what),
                    "before": round(p["win_before"]), "after": round(p["win_after"]),
                    "wrong": _wrong(p), "better": _better(p), "best": p["best"]["san"], "best_uci": p["best"]["uci"],
                    "clock": p.get("clock"),
                    "show": "Show the fork" if m and m["side"] == "allowed" and m["tag"] == "fork" else "Show what happens"})
    return out


def _on_time(meta: dict) -> bool:
    return "time" in (meta.get("termination") or "").lower()


def tell(review: dict, meta: dict) -> dict:
    """The one-line story of a game, with the turning point it is about (or None)."""
    points = turning_points(review, meta)
    me = meta.get("user_color")
    result = meta.get("result")
    wins = [round(p["eval"]["win"] if me != "black" else 100 - p["eval"]["win"]) for p in review["positions"]]
    won = me and result in ("1-0", "0-1") and (result == "1-0") == (me == "white")
    drawn = result == "1/2-1/2"
    main = max(points, key=lambda t: t["before"] - t["after"], default=None)
    better = f"{main['best']} was better. {main['better']}" if main else ""
    end = wins[-2] if len(wins) > 1 else 50
    if not me:
        title, text = "", ""
    elif won:
        low = main["short"][0].lower() + main["short"][1:] if main and main["short"].startswith("You ") else main and main["short"]
        title = f"You won, but {low}" if main else "A clean win"
        text = better if main else "No move of yours cost much."
    elif not drawn and _on_time(meta) and end >= 40:
        title = "You were winning, then ran out of time" if end >= 70 else "You ran out of time in a playable position"
        low = main and (main["short"][0].lower() + main["short"][1:] if main["short"].startswith("You ") else main["short"])
        text = f"Before that, {low}." if main else "No move of yours cost much: the clock did."
    elif main:
        title, text = main["title"], better
    else:
        title = "A steady draw" if drawn else "No single move lost this one"
        text = "No move of yours cost much." if drawn else "It slipped away in small steps."
    return {"title": title, "text": text, "point": main, "points": [t["index"] for t in points], "wins": wins,
            "fen": review["positions"][main["index"]]["fen"] if main else review["positions"][-1]["fen"]}


def stories(db, ids: list[str], build: bool = True) -> dict[str, dict]:
    """The stories of these games (those that are analysed), built once and kept until the review changes.
    With build=False only the ones that are ready: building takes about 0.1 s a game."""
    out: dict[str, dict] = {}
    with db.connect() as c:
        c.executescript(SCHEMA)
        rows = c.execute("SELECT r.game_id, r.created_at, s.version, s.review_at, s.data FROM reviews r "
                         "LEFT JOIN game_story s ON s.game_id = r.game_id "
                         "WHERE r.game_id IN (SELECT value FROM json_each(?))", (json.dumps(ids),)).fetchall()
    fresh = []
    for r in rows:
        if r["version"] == VERSION and r["review_at"] == r["created_at"]:
            out[r["game_id"]] = json.loads(r["data"])
            continue
        if not build:
            continue
        game, review = db.get_game(r["game_id"]), db.get_review(r["game_id"])
        modes.derive(review, game, modes.default_mode(game.get("time_class")))
        out[r["game_id"]] = tell(review, game)
        fresh.append((r["game_id"], VERSION, r["created_at"], json.dumps(out[r["game_id"]])))
    if fresh:
        with db.connect() as c:
            c.executemany("INSERT INTO game_story(game_id, version, review_at, data) VALUES(?, ?, ?, ?) "
                          "ON CONFLICT(game_id) DO UPDATE SET version = excluded.version, "
                          "review_at = excluded.review_at, data = excluded.data", fresh)
    return out
