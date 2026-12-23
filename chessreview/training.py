"""Training: puzzles, safety drills and opening drills built from your own reviewed games.

Three kinds of exercise, all taken from positions in your games:
  tactic   a position where one move clearly wins (Stockfish's best is 15+ win% points better
           than the 2nd best) and the tactics detector names the idea (fork, pin, ...), or a
           forced mate in 1-3. From both sides of the board: your misses come first.
  safety   a position where your move left something en prise or allowed a tactic. The task
           is only to find a safe, good move: the habit that prevents hanging pieces.
  opening  (not positions your opening course covers: those are practised there)
           a position from your first 12 moves that you reached in 2+ games and where your
           usual move costs winning chances. Grouped like the Patterns page (1.Nf3 d5, 1.e4 b6).

Answers are checked against Stockfish's stored lines first; any other move is checked with a
short Stockfish search comparing it with the expected move (same search, so the numbers are
comparable). Progress uses Leitner boxes: right answers come back after 1, 3, 7, 21, 60 days,
wrong ones within the session.

Per-game extraction is cached in `train_facts` (VERSION + review time), like patterns.
"""
from __future__ import annotations

import json
import os
import statistics
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from multiprocessing import get_context  # spawn: forking a server thread can hang on Linux
from typing import Optional

import chess
import chess.engine

from . import modes
from .human import GOOD_LOSS
from .review import mover_mate, mover_win

VERSION = 4
OPENING_PLIES = 24          # moves 1-12
MIN_GAP = 15.0              # win% points between the best and the 2nd best move for a tactic puzzle
MIN_WIN = 45.0              # the solution must leave the solver at least this well off
MAX_STEPS = 3               # solver moves in a puzzle line
TOLERANCE = 5.0             # win% points a different move may lose vs the expected one and still count
OPENING_MIN_SEEN = 2
OPENING_MIN_LOSS = 0.04     # average expected-points loss of your moves in a position to call it a leak
BOXES_DAYS = (0, 1, 3, 7, 21, 60)
RETRY_SECONDS = 10 * 60

THEMES = {
    "free-capture": "Free material", "fork": "Forks", "pin": "Pins", "skewer": "Skewers",
    "discovered": "Discovered attacks", "mate": "Checkmate", "mate-threat": "Mating attacks",
    "back-rank": "Back-rank mates", "sacrifice": "Sacrifices", "trapped": "Trapped pieces",
}
SAFETY = {"hanging", "fork", "pin", "skewer", "discovered", "mate-threat", "back-rank", "trapped", "free-capture"}
GOOD_CLASSES = {"great", "best", "excellent", "good", "forced", "course"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS train_facts (
    game_id TEXT PRIMARY KEY REFERENCES games(id) ON DELETE CASCADE,
    version INTEGER, review_at INTEGER, data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS train_progress (
    item_id TEXT PRIMARY KEY, box INTEGER NOT NULL DEFAULT 0, due INTEGER NOT NULL DEFAULT 0,
    seen INTEGER NOT NULL DEFAULT 0, correct INTEGER NOT NULL DEFAULT 0, last INTEGER, last_ok INTEGER
);
"""


# --------------------------------------------------------------------------- per game

def _strip(text: str) -> str:
    for prefix in ("Found: ", "Missed: ", "Refutation: "):
        if text.startswith(prefix):
            return text[len(prefix):]
    return text


def _good_set(p: dict, color: chess.Color) -> list[str]:
    wb = mover_win(p["best"]["eval"], color)
    out = [p["best"]["uci"]]
    for a in p.get("alternatives", []):
        if (wb - mover_win(a["eval"], color)) / 100 < GOOD_LOSS:
            out.append(a["uci"])
    return out


def _context(game: dict, p: dict, mine: bool) -> dict:
    me = game["user_color"]
    opp = "black" if me == "white" else "white"
    return {"game_id": game["id"], "ply": p["ply"], "move_number": p["move_number"], "color": p["color"],
            "opponent": game.get(opp), "opponent_elo": game.get(f"{opp}_elo"), "end_time": game.get("end_time"),
            "mine": mine, "played_san": p["san"], "played_uci": p["uci"], "played_class": p["classification"],
            "win_after": p.get("win_after")}


def extract(game: dict, review: dict) -> dict:
    """Puzzles, safety drills and opening positions from one reviewed game."""
    from .course import covered  # course needs this module
    modes.derive(review, game, modes.default_mode(game.get("time_class")))
    taught = covered([p["uci"] for p in review["plies"]], game["user_color"])
    me = game["user_color"]
    positions, plies = review["positions"], review["plies"]
    puzzles, safety, opening = [], [], []
    path: list[str] = []
    for i, p in enumerate(plies):
        color = chess.WHITE if p["color"] == "white" else chess.BLACK
        mine = p["color"] == me
        fen = positions[i]["fen"]
        best, alts = p["best"], p.get("alternatives") or []
        line = best.get("line") or []
        good = _good_set(p, color)
        human = p.get("human") or {}
        lz = p.get("leela") or {}
        ctx = _context(game, p, mine)
        solved = p["uci"] in good or p["classification"] in GOOD_CLASSES

        # ---- tactic puzzle
        if alts and line:
            wb, w2 = mover_win(best["eval"], color), mover_win(alts[0]["eval"], color)
            mm = mover_mate(best["eval"], color)
            motifs = [m for m in p.get("motifs", []) if m.get("side") in ("missed", "found")
                      and m.get("ply", 0) % 2 == 0 and m.get("ply", 0) <= 2 * (MAX_STEPS - 1)]
            # a "found" motif describes the played move's line; only use it when that is the best line
            motifs = [m for m in motifs if m["side"] == "missed" or p["uci"] == best["uci"]]
            themes = sorted({m["tag"] for m in motifs if m["tag"] in THEMES})
            last = max([m.get("ply", 0) for m in motifs if m["tag"] in THEMES], default=None)
            if mm is not None and 1 <= mm <= MAX_STEPS:
                themes = sorted(set(themes) | {"mate"})
                last = 2 * mm - 2
            if themes and last is not None and wb - w2 >= MIN_GAP and wb >= MIN_WIN and len(line) > last:
                puzzles.append({
                    "id": f"t:{game['id']}:{p['ply']}", "kind": "tactic", "themes": themes, "fen": fen,
                    "solution": [m["uci"] for m in line[:last + 1]], "solution_san": [m["san"] for m in line[:last + 1]],
                    "good_first": good, "win": round(wb, 1), "gap": round(wb - w2, 1), "mate": mm,
                    "explain": [_strip(m["text"]) for m in motifs if m["tag"] in THEMES][:3],
                    "maia": human.get("p_good"), "leela": lz.get("p_good"), "solved_in_game": solved, **ctx})

        # ---- safety drill: your move allowed a tactic straight away
        if mine and p["classification"] in ("mistake", "blunder"):
            allowed = [m for m in p.get("motifs", []) if m.get("side") == "allowed" and m["tag"] in SAFETY
                       and m.get("ply", 0) <= 2]
            if allowed:
                safety.append({
                    "id": f"s:{game['id']}:{p['ply']}", "kind": "safety", "themes": sorted({m["tag"] for m in allowed}),
                    "fen": fen, "solution": [best["uci"]], "solution_san": [best["san"]], "good_first": good,
                    "win": round(mover_win(best["eval"], color), 1), "loss": p["loss"],
                    "explain": [_strip(m["text"]) for m in allowed][:2],
                    "maia": human.get("p_good"), "leela": lz.get("p_good"),
                    "leela_tags": lz.get("tags", []), **ctx})

        # ---- opening position (yours to move)
        if i < OPENING_PLIES and mine and i not in taught:
            opening.append({"key": " ".join(fen.split()[:4]), "fen": fen, "path": list(path), "uci": p["uci"],
                            "san": p["san"], "loss": p["loss"], "cls": p["classification"],
                            "best_uci": best["uci"], "best_san": best["san"], "good": good,
                            "good_san": [best["san"]] + [a["san"] for a in alts if a["uci"] in good],
                            "game_id": game["id"], "ply": p["ply"], "end_time": game.get("end_time")})
        path.append(p["san"])

    sans = [p["san"] for p in plies[:2]]
    group = f"1.{sans[0]} {sans[1]}" if len(sans) == 2 else None   # like the Patterns page: 1.Nf3 d5, 1.e4 b6
    return {"puzzles": puzzles, "safety": safety, "opening": opening, "group": group, "color": me,
            "result": _outcome(game), "end_time": game.get("end_time"), "time_class": game.get("time_class")}


def _outcome(game: dict) -> Optional[str]:
    r, me = game.get("result"), game.get("user_color")
    if r == "1/2-1/2":
        return "draw"
    if r in ("1-0", "0-1") and me in ("white", "black"):
        return "win" if (r == "1-0") == (me == "white") else "loss"
    return None


def _extract_job(job: tuple[dict, str]) -> tuple[str, str]:
    game, review_json = job
    return game["id"], json.dumps(extract(game, json.loads(review_json)), separators=(",", ":"))


def load(db, time_class: Optional[str] = "blitz", progress=None) -> list[dict]:
    """Per-game training facts for reviewed games (oldest first), building stale ones."""
    with db.connect() as c:
        c.executescript(SCHEMA)
        rows = c.execute(
            "SELECT g.*, r.created_at AS review_at, f.version AS f_version, f.review_at AS f_review_at "
            "FROM games g JOIN reviews r ON r.game_id = g.id LEFT JOIN train_facts f ON f.game_id = g.id "
            + ("WHERE g.time_class = ? " if time_class else "") + "ORDER BY g.end_time",
            (time_class,) if time_class else ()).fetchall()
    rows = [dict(r) for r in rows if r["user_color"] in ("white", "black")]
    stale = [r for r in rows if r["f_version"] != VERSION or r["f_review_at"] != r["review_at"]]
    if stale:
        with db.connect() as c:
            reviews = {g["id"]: c.execute("SELECT data FROM reviews WHERE game_id = ?", (g["id"],)).fetchone()["data"]
                       for g in stale}
        jobs = [({k: g[k] for k in g if not k.startswith("f_")}, reviews[g["id"]]) for g in stale]
        workers = min(os.cpu_count() or 2, 12) if len(jobs) >= 40 else 1
        built: list[tuple[str, str]] = []
        if workers > 1:
            try:
                with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
                    for k, res in enumerate(pool.map(_extract_job, jobs, chunksize=8)):
                        built.append(res)
                        if progress:
                            progress(k + 1, len(jobs))
            except BrokenProcessPool:
                built, workers = [], 1
        if workers <= 1:
            for k, job in enumerate(jobs):
                built.append(_extract_job(job))
                if progress:
                    progress(k + 1, len(jobs))
        at = {g["id"]: g["review_at"] for g in stale}
        with db.connect() as c:
            c.executemany("INSERT INTO train_facts(game_id, version, review_at, data) VALUES(?, ?, ?, ?) "
                          "ON CONFLICT(game_id) DO UPDATE SET version = excluded.version, "
                          "review_at = excluded.review_at, data = excluded.data",
                          [(gid, VERSION, at[gid], data) for gid, data in built])
    ids = [r["id"] for r in rows]
    with db.connect() as c:
        data = {r["game_id"]: r["data"] for r in c.execute("SELECT game_id, data FROM train_facts")}
    return [json.loads(data[i]) for i in ids if i in data]


# --------------------------------------------------------------------------- the bank

def _priority(item: dict) -> float:
    """Lower first: your own misses, then puzzles of medium difficulty for your rating, newest first."""
    own = 0 if item.get("mine") and not item.get("solved_in_game", False) else 1
    maia = item.get("maia")
    fit = abs((maia if maia is not None else 0.4) - 0.4)       # ~40% of players at the rating find it
    return own * 10 + fit * 4 - (item.get("end_time") or 0) / 1e10


def _opening_items(recs: list[dict]) -> dict:
    """Opening positions you reached 2+ times, and the groups (1.Nf3 d5, 1.e4 b6) they belong to."""
    by_key: dict[str, list[dict]] = defaultdict(list)
    groups: dict[str, dict] = {}
    for r in recs:
        g = r.get("group")
        if not g:
            continue
        grp = groups.setdefault(g, {"key": g, "color": r["color"], "games": 0, "wins": 0, "draws": 0, "losses": 0,
                                    "keys": set()})
        grp["games"] += 1
        grp[{"win": "wins", "draw": "draws", "loss": "losses"}.get(r["result"], "draws")] += 1
        for n in r["opening"]:
            if n["ply"] <= 2:   # your first move is a repertoire choice: advice, not a drill
                continue
            n = dict(n, group=g)
            by_key[n["key"]].append(n)
            grp["keys"].add(n["key"])
    items = {}
    for key, nodes in by_key.items():
        if len(nodes) < OPENING_MIN_SEEN:
            continue
        losses = [n["loss"] for n in nodes]
        mean = statistics.fmean(losses)
        played = Counter(n["san"] for n in nodes)
        main_san, main_n = played.most_common(1)[0]
        main_loss = statistics.fmean(n["loss"] for n in nodes if n["san"] == main_san)
        good_san = {s for n in nodes for s in n["good_san"]}
        # a leak is a costly habit: your usual move loses ground and Stockfish never rated it a good move here
        if main_loss < OPENING_MIN_LOSS or main_san in good_san:
            continue
        latest = max(nodes, key=lambda n: n.get("end_time") or 0)
        groups_here = Counter(n["group"] for n in nodes)
        item_id = "o:" + key
        items[item_id] = {
            "id": item_id, "kind": "opening", "themes": ["opening"], "fen": latest["fen"], "key": key,
            "group": groups_here.most_common(1)[0][0], "groups": sorted(groups_here),
            "path": latest["path"], "seen": len(nodes), "played": played.most_common(),
            "main_san": main_san, "main_n": main_n, "main_loss": round(main_loss, 4), "mean_loss": round(mean, 4),
            "cost": round(sum(losses) * 100, 1),
            "solution": [latest["best_uci"]], "solution_san": [latest["best_san"]],
            "good_first": sorted({u for n in nodes for u in n["good"]}),
            "good_san": sorted({s for n in nodes for s in n["good_san"]}),
            "game_ids": [n["game_id"] for n in sorted(nodes, key=lambda n: -(n.get("end_time") or 0))][:5],
            "mine": True, "end_time": latest.get("end_time"), "color": "white" if key.split()[1] == "w" else "black",
        }
    for g in groups.values():
        g["keys"] = sorted(g["keys"])
    return {"items": items, "groups": groups}


def build_bank(recs: list[dict]) -> dict:
    items: dict[str, dict] = {}
    for r in recs:
        for it in r["puzzles"] + r["safety"]:
            items[it["id"]] = it
    op = _opening_items(recs)
    items.update(op["items"])
    for it in items.values():
        it["priority"] = _priority(it) if it["kind"] != "opening" else -it["cost"]
    return {"items": items, "groups": op["groups"], "games": len(recs), "built": int(time.time())}


def main_lines(recs: list[dict], group: str, plies: int = 16) -> list[dict]:
    """The line you most often reach in a group: at each step the most common move."""
    games = [r for r in recs if r.get("group") == group]
    seqs = []
    for r in games:
        seq = [n["path"] + [n["san"]] for n in r["opening"]]
        if seq:
            seqs.append(max(seq, key=len))
    out, prefix = [], []
    for _ in range(plies):
        nxt = Counter(s[len(prefix)] for s in seqs if len(s) > len(prefix) and s[:len(prefix)] == prefix)
        if not nxt:
            break
        san, n = nxt.most_common(1)[0]
        if n < 2:
            break
        out.append({"san": san, "n": n})
        prefix.append(san)
    return out


# --------------------------------------------------------------------------- progress (Leitner boxes)

QUESTIONS = {
    "free-capture": "Is something of theirs loose or badly protected?", "fork": "Can one piece attack two things at once?",
    "pin": "Is a piece standing in front of the king or queen?", "skewer": "Can you hit a big piece with something behind it?",
    "discovered": "What opens up when a piece steps away?", "mate": "Which checks do you have?",
    "mate-threat": "How safe is their king?", "back-rank": "Who guards their back rank?",
    "sacrifice": "What would you win if you gave something up first?", "trapped": "Which of their pieces has no way out?",
}


def question(item: dict) -> str:
    """The first hint: what to look for, without naming a move."""
    if item["kind"] == "opening":
        return "Which move develops or fights for the centre?"
    if item["kind"] == "safety":
        them = "Black" if item["color"] == "white" else "White"
        return f"What is {them} threatening to take or attack?"
    return next((QUESTIONS[t] for t in item["themes"] if t in QUESTIONS), "Look at checks and captures first.")


def headline(item: dict) -> str:
    """What the exercise asks, in one line, without giving the move away."""
    if item["kind"] == "opening":
        return "Find the best opening move"
    if item["kind"] == "safety":
        if item.get("win", 50) >= 65:
            return "You were ahead here. Find a move that keeps it."
        return "Your move here went wrong. Find a safe one."
    names = {"free-capture": "something to win", "fork": "a fork", "pin": "a strong pin", "skewer": "a skewer",
             "discovered": "a discovered attack", "mate": "a forced mate", "mate-threat": "a mating attack",
             "back-rank": "a back-rank attack", "sacrifice": "a strong sacrifice", "trapped": "a piece to trap"}
    what = names["mate"] if "mate" in item["themes"] else next((names[t] for t in item["themes"] if t in names), "a strong move")
    if item.get("mine") and not item.get("solved_in_game"):
        return f"You had {what} here. Find it."
    return f"There is {what} here. Find it."


def progress_map(db) -> dict[str, dict]:
    with db.connect() as c:
        c.executescript(SCHEMA)
        return {r["item_id"]: dict(r) for r in c.execute("SELECT * FROM train_progress")}


def record(db, item_id: str, ok: bool, now: Optional[int] = None) -> dict:
    now = now or int(time.time())
    with db.connect() as c:
        c.executescript(SCHEMA)
        row = c.execute("SELECT * FROM train_progress WHERE item_id = ?", (item_id,)).fetchone()
        box = (row["box"] if row else 0)
        box = min(box + 1, len(BOXES_DAYS) - 1) if ok else 0
        due = now + (BOXES_DAYS[box] * 86400 if ok else RETRY_SECONDS)
        seen = (row["seen"] if row else 0) + 1
        correct = (row["correct"] if row else 0) + (1 if ok else 0)
        c.execute("INSERT INTO train_progress(item_id, box, due, seen, correct, last, last_ok) VALUES(?,?,?,?,?,?,?) "
                  "ON CONFLICT(item_id) DO UPDATE SET box=excluded.box, due=excluded.due, seen=excluded.seen, "
                  "correct=excluded.correct, last=excluded.last, last_ok=excluded.last_ok",
                  (item_id, box, due, seen, correct, now, int(ok)))
    return {"box": box, "due": due, "seen": seen, "correct": correct}


def matches(item: dict, kind: Optional[str], theme: Optional[str], group: Optional[str]) -> bool:
    if kind and item["kind"] != kind:
        return False
    if theme == "mine":
        return bool(item.get("mine")) and not item.get("solved_in_game", False)
    if theme and theme not in item["themes"]:
        return False
    if group and group not in item.get("groups", [item.get("group")]):
        return False
    return True


def select_next(bank: dict, prog: dict, kind: Optional[str] = None, theme: Optional[str] = None,
                group: Optional[str] = None, exclude: tuple = (), now: Optional[int] = None) -> Optional[dict]:
    """Due reviews first (oldest due), then new items by priority, then the soonest-due ones."""
    now = now or int(time.time())
    cands = [it for it in bank["items"].values() if matches(it, kind, theme, group) and it["id"] not in exclude]
    if not cands:
        return None
    due = [it for it in cands if it["id"] in prog and prog[it["id"]]["due"] <= now]
    if due:
        return min(due, key=lambda it: prog[it["id"]]["due"])
    new = [it for it in cands if it["id"] not in prog]
    if new:
        return min(new, key=lambda it: it["priority"])
    return min(cands, key=lambda it: prog[it["id"]]["due"])


def counts(bank: dict, prog: dict, kind: str, theme: Optional[str] = None, group: Optional[str] = None,
           now: Optional[int] = None) -> dict:
    now = now or int(time.time())
    its = [it for it in bank["items"].values() if matches(it, kind, theme, group)]
    seen = [it for it in its if it["id"] in prog]
    return {"total": len(its), "new": len(its) - len(seen),
            "due": sum(1 for it in seen if prog[it["id"]]["due"] <= now),
            "learned": sum(1 for it in seen if prog[it["id"]]["box"] >= 3),
            "own_missed": sum(1 for it in its if it.get("mine") and not it.get("solved_in_game", False))}


# --------------------------------------------------------------------------- checking a move

def position_at(item: dict, step: int) -> chess.Board:
    """The board before the solver's move number `step` (0-based) of the expected line."""
    board = chess.Board(item["fen"])
    for u in item["solution"][:2 * step]:
        board.push_uci(u)
    return board


def check_move(item: dict, step: int, uci: str, engine: Optional[chess.engine.SimpleEngine] = None,
               think: float = 0.6) -> dict:
    """Is `uci` right at this step? Returns ok, and what happens next."""
    board = position_at(item, step)
    try:
        move = chess.Move.from_uci(uci)
    except ValueError:
        return {"ok": False, "illegal": True}
    if move not in board.legal_moves:
        return {"ok": False, "illegal": True}
    expected = chess.Move.from_uci(item["solution"][2 * step])
    accepted = {expected}
    if step == 0:
        accepted |= {chess.Move.from_uci(u) for u in item.get("good_first", [])}
    steps = (len(item["solution"]) + 1) // 2
    san = board.san(move)
    if move in accepted:
        if move == expected and step + 1 < steps:
            reply = chess.Move.from_uci(item["solution"][2 * step + 1])
            return {"ok": True, "san": san, "done": False, "reply": {"uci": reply.uci(), "san": _san_after(board, move, reply)}}
        return {"ok": True, "san": san, "done": True, "alt": move != expected}
    if engine is None:
        return {"ok": False, "san": san, "checked": False}
    verdict = compare(board, expected, move, engine, think)
    if verdict["user_win"] >= verdict["expected_win"] - TOLERANCE and (item["kind"] != "tactic" or verdict["user_win"] >= MIN_WIN):
        return {"ok": True, "san": san, "done": True, "alt": True, **verdict}
    return {"ok": False, "san": san, "checked": True, **verdict}


def _san_after(board: chess.Board, move: chess.Move, reply: chess.Move) -> str:
    b = board.copy()
    b.push(move)
    return b.san(reply)


def compare(board: chess.Board, expected: chess.Move, move: chess.Move, engine, think: float = 0.6) -> dict:
    """Both moves in one search (root_moves), so their scores are comparable. Win% for the mover."""
    infos = engine.analyse(board, chess.engine.Limit(time=think), multipv=2, root_moves=[expected, move])
    color = board.turn
    out = {}
    for info in infos:
        pv = info.get("pv") or []
        if not pv:
            continue
        wins = info["score"].pov(color).wdl(model="lichess").expectation() * 100
        key = "expected_win" if pv[0] == expected else "user_win"
        out[key] = round(wins, 1)
        if pv[0] == move and len(pv) > 1:
            b = board.copy()
            b.push(move)
            out["refutation"] = {"uci": pv[1].uci(), "san": b.san(pv[1])}
    out.setdefault("expected_win", 100.0)
    out.setdefault("user_win", 0.0)
    return out


# --------------------------------------------------------------------------- recommendations

def recommendations(agg: Optional[dict], bank: dict, prog: dict) -> list[dict]:
    """What to train, most useful first, each with the evidence from your games."""
    recs: list[dict] = []
    if agg:
        tac = agg.get("tactics") or {}
        allowed = {r["tag"]: r for r in tac.get("allowed", [])}
        missed = {r["tag"]: r for r in tac.get("missed", [])}
        hang = allowed.get("hanging")
        if hang and hang["me"] >= hang["opp"]:
            recs.append({"kind": "safety", "theme": None, "score": hang["me"] + 10 * max(0, hang.get("z", 0)),
                         "title": "Blunder check: keep your pieces safe",
                         "why": f"You leave pieces hanging {hang['me']:.0f} times per 100 games (opponents {hang['opp']:.0f}). "
                                "Safety drills replay your own positions: find a move that keeps everything protected.",
                         "lesson": "safety", "count": counts(bank, prog, "safety")})
        for tag, label in THEMES.items():
            a, m = allowed.get(tag), missed.get(tag)
            if not a and not m:
                continue
            me = (a["me"] if a else 0) + (m["me"] if m else 0)
            opp = (a["opp"] if a else 0) + (m["opp"] if m else 0)
            z = max(a.get("z", 0) if a else 0, m.get("z", 0) if m else 0)
            parts = []
            if a and a["me"] >= 5:
                parts.append(f"your mistakes allow {label.lower()} {a['me']:.0f} times per 100 games (opponents {a['opp']:.0f})")
            if m and m["me"] >= 5:
                parts.append(f"you miss {label.lower()} {m['me']:.0f} times per 100 games (opponents {m['opp']:.0f})")
            if not parts:
                continue
            c = counts(bank, prog, "tactic", tag)
            if not c["total"]:
                continue
            recs.append({"kind": "tactic", "theme": tag, "score": me * (1.25 if me > opp else 1.0) + 8 * max(0, z),
                         "title": f"{label}", "why": parts[0][0].upper() + parts[0][1:] + ("; " + parts[1] if len(parts) > 1 else "") + ".",
                         "lesson": tag, "count": c})
        lz = (agg.get("leela") or {}).get("me")
        if lz and lz.get("errors"):
            c = counts(bank, prog, "tactic", "mine")
            recs.append({"kind": "tactic", "theme": "mine", "score": lz.get("pattern_pct", 0) * 0.6,
                         "title": "Your own blind spots",
                         "why": f"{lz['pattern_pct']:.0f}% of your mistakes are positions a strong player solves at a glance "
                                "(Leela). These puzzles are the tactics you missed in your games.",
                         "lesson": None, "count": c})
    # openings: the biggest leaks by total cost
    groups = bank.get("groups", {})
    for g, grp in sorted(groups.items(), key=lambda kv: -kv[1]["games"]):
        c = counts(bank, prog, "opening", group=g)
        if grp["games"] < 8 or not c["total"]:
            continue
        per_game = sum(it["cost"] for it in bank["items"].values()
                       if it["kind"] == "opening" and it.get("group") == g) / grp["games"]
        # an opening leak matters less at club level than a hanging piece: the game is long, and
        # Stockfish's small edges often don't decide it, so weigh it down
        recs.append({"kind": "opening", "group": g, "score": per_game * 4,
                     "title": f"Opening: {g}",
                     "why": f"In {grp['games']} games, your usual moves in {c['total']} positions you reach often cost "
                            f"about {per_game:.0f}% winning chances per game (Stockfish).",
                     "lesson": None, "count": c})
    recs.sort(key=lambda r: -r["score"])
    return recs


def opening_advice(agg: Optional[dict]) -> list[dict]:
    """Which of your replies work: compare your choices against the same first move."""
    if not agg:
        return []
    out = []
    rows = (agg.get("openings") or {}).get("black") or []
    by_first: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        first = r["key"].split(" ")[0]
        if r["games"] >= 10:
            by_first[first].append(r)
    for first, rs in by_first.items():
        if len(rs) < 2:
            continue
        main = max(rs, key=lambda r: r["games"])
        for r in rs:
            if r is main:
                continue
            d_open = (r.get("win_after_opening") or 0) - (main.get("win_after_opening") or 0)
            d_score = r["score"] - main["score"]
            if d_open >= 6 and d_score >= 0:
                out.append({"kind": "switch", "first": first, "better": r["key"], "main": main["key"],
                            "text": f"Against {first} you mostly play {main['key'].split(' ', 1)[1]} ({main['games']} games), "
                                    f"but with {r['key'].split(' ', 1)[1]} you stand better after move 12 "
                                    f"({r['win_after_opening']:.0f}% vs {main['win_after_opening']:.0f}% winning chances) "
                                    f"and score more ({r['score']:.0f}% vs {main['score']:.0f}%, {r['games']} games). "
                                    f"Consider playing {r['key'].split(' ', 1)[1]} more often."})
    for side, key in (("white", "white_reply"), ("black", "black")):
        for r in (agg.get("openings") or {}).get(key) or []:
            if r["games"] >= 15 and r.get("opening_errors_game", 0) >= 1.8:
                out.append({"kind": "drill", "group": r["key"],
                            "text": f"{r['key']}: {r['opening_errors_game']:.1f} mistakes per game in moves 1–12 over "
                                    f"{r['games']} games. Drill the positions below."})
    return out
