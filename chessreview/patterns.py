"""Cross-game patterns (step 4): what keeps happening across your games.

Two stages:
  extract(game, review)  one compact record per game: every move of both players with its
                         phase, grade, clock, motifs and positional facts, plus opening and
                         conversion facts. Cached in the game_facts table (VERSION + review time).
  aggregate(records)     tables and findings over many games.

Every number for you is shown next to the same number for your opponents in the same games:
they are your rating and played the same time control, so they are the fair baseline
("blunders go up under 15 seconds" is only your problem if it goes up more for you).
A finding is only stated when the difference is clear: a two-proportion z-test with |z| >= 2
and a minimum sample.
"""
from __future__ import annotations

import io
import math
import re
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from multiprocessing import get_context  # spawn: forking a server thread can hang on Linux
from typing import Iterable, Optional

import chess
import chess.pgn

from . import leela, modes
from .positional import is_endgame
from .review import BAD, mover_win, parse_time_control

VERSION = 8                # bump when extract() changes: cached records are rebuilt
PHASES = ("opening", "middlegame", "endgame")
OPENING_MOVES = 12         # moves 1-12 are the opening (unless it is already an endgame)
CLOCK_SHARES = (2 / 3, 1 / 3, 1 / 6, 1 / 12)  # of the starting clock: 3|0 -> 2:00, 1:00, 0:30, 0:15
SPENT = ((1, "under 1s"), (3, "1–3s"), (10, "3–10s"), (None, "10s+"))
WINNING = 85.0             # your winning chances (%): clearly winning (about +3.5)
LOSING = 15.0
Z_MIN = 2.5                # a difference must be this clear to be stated: with ~60 comparisons,
                           # z >= 2 would let 2-3 differences through on luck alone
MIN_MOVES = 150            # ...and rest on at least this many moves on each side
MIN_GAMES = 10             # openings: at least this many games
ERRORS = ("mistake", "blunder")


# --------------------------------------------------------------------------- per game

def _opening(pgn: str) -> dict:
    h = chess.pgn.read_headers(io.StringIO(pgn)) or {}
    url = h.get("ECOUrl", "")
    slug = url.rsplit("/", 1)[-1] if url else ""
    cut = re.search(r"(\.\.\.)?\d+\.", slug)  # the move list starts: "-2.d4-Bb7" or "...3.Nc3-e6"
    if cut:
        slug = slug[:cut.start()]
    words = [w for w in slug.split("-") if w]
    name = " ".join(words) or h.get("Opening", "") or "Unknown"
    family = name
    for i, w in enumerate(words):
        if w in ("Defense", "Opening", "Game", "Gambit", "Attack", "System", "Countergambit"):
            family = " ".join(words[:i + 1])
            break
    return {"eco": h.get("ECO", ""), "name": name, "family": family}


def _bucket_clock(clock: Optional[float], base: Optional[float]) -> Optional[int]:
    if clock is None or not base:
        return None
    for i, share in enumerate(CLOCK_SHARES):
        if clock >= share * base:
            return i
    return len(CLOCK_SHARES)


def _bucket_spent(spent: Optional[float]) -> Optional[int]:
    if spent is None:
        return None
    for i, (limit, _) in enumerate(SPENT):
        if limit is None or spent < limit:
            return i
    return None


def extract(game: dict, review: dict) -> dict:
    """One game -> compact record. `review` is modified (modes.derive runs on it)."""
    modes.derive(review, game, modes.default_mode(game.get("time_class")))
    me = game["user_color"]
    my_color = chess.WHITE if me == "white" else chess.BLACK
    tc = parse_time_control(game.get("time_control"))
    base = tc[0] if tc else None
    positions, plies = review["positions"], review["plies"]

    moves = []
    for i, p in enumerate(plies):
        board = chess.Board(positions[i]["fen"])
        lz = p.get("leela")
        lz_tags = []
        if lz:  # judged on Stockfish's grade, not the mode's, so every mode counts the same moves
            color = chess.WHITE if p["color"] == "white" else chess.BLACK
            lz_tags = leela.leela_notes(p["engine_classification"], p, positions, i, mover_win(p["eval_after"], color))[1]
        phase = "endgame" if is_endgame(board) else "opening" if p["move_number"] <= OPENING_MOVES else "middlegame"
        moves.append({
            "me": p["color"] == me, "n": p["move_number"], "ph": phase,
            "c": "course" if p["classification"] == "course" else p["engine_classification"], "cm": p["classification"], "acc": p.get("accuracy"),
            "loss": p["loss"], "clk": p.get("clock"), "t": p.get("time_spent"),
            "cb": _bucket_clock(p.get("clock"), base), "tb": _bucket_spent(p.get("time_spent")),
            "w": mover_win(p["eval_before"], chess.WHITE if p["color"] == "white" else chess.BLACK),
            "al": sorted({m["tag"] for m in p["motifs"] if m["side"] == "allowed"}),
            "mi": sorted({m["tag"] for m in p["motifs"] if m["side"] == "missed"}),
            "fo": sorted({m["tag"] for m in p["motifs"] if m["side"] == "found"}),
            "po": sorted({f["tag"] for f in p["positional"] if f["side"] == "allowed"}),
            "h": (p.get("human") or {}).get("tags", []),
            "lt": "long-term" in p["mode_tags"],
            "lz": lz_tags,
            "li": (lz["played_rank"] == 1) if lz else None,  # your move = a strong player's first instinct
        })

    wins = [mover_win(pos["eval"], my_color) for pos in positions]
    result = game.get("result")
    outcome = "draw" if result == "1/2-1/2" else "win" if (result == "1-0") == (me == "white") else "loss"
    thrown = None
    if outcome != "win":
        peak = next((i for i, w in enumerate(wins) if w >= WINNING), None)
        if peak is not None:
            # the move that let the win go: your biggest drop between the peak and the first
            # position where you are no longer better (under 60%)
            end = next((i for i in range(peak, len(plies)) if wins[i + 1] < 60), len(plies) - 1)
            mine_between = [i for i in range(peak, end + 1) if plies[i]["color"] == me]
            if mine_between:
                i = max(mine_between, key=lambda i: wins[i] - wins[i + 1])
                m = moves[i]
                thrown = {"n": m["n"], "ph": m["ph"], "clk": m["clk"], "c": m["c"], "ply": i,
                          "drop": round(wins[i] - wins[i + 1], 1)}
    after_opening = min(2 * OPENING_MOVES, len(positions) - 1)
    my_elo = game.get(f"{me}_elo")
    opp = "black" if me == "white" else "white"
    first = [p["san"] for p in plies[:4]]
    return {
        "id": game["id"], "end": game.get("end_time"), "tc": game.get("time_control"), "class": game.get("time_class"),
        "base": base, "color": me, "outcome": outcome, "termination": game.get("termination"),
        "elo": my_elo, "opp_elo": game.get(f"{opp}_elo"),
        "acc": review["summary"][me]["accuracy"], "opp_acc": review["summary"][opp]["accuracy"],
        "opening": _opening(game.get("pgn", "")), "first": first,
        "win_after_opening": round(wins[after_opening], 1) if len(plies) >= 2 * OPENING_MOVES else None,
        "max_win": round(max(wins[1:] or [50.0]), 1), "min_win": round(min(wins[1:] or [50.0]), 1),
        "final_win": round(wins[-1], 1), "thrown": thrown,
        "end_clock": next((m["clk"] for m in reversed(moves) if m["me"]), None),
        "end_clock_opp": next((m["clk"] for m in reversed(moves) if not m["me"]), None),
        "moves": moves,
    }


# --------------------------------------------------------------------------- cache

SCHEMA = """
CREATE TABLE IF NOT EXISTS game_facts (
    game_id TEXT PRIMARY KEY REFERENCES games(id) ON DELETE CASCADE,
    version INTEGER, review_at INTEGER, data TEXT NOT NULL
);
"""


def _extract_job(args):
    import json
    game, review_json = args
    return game["id"], json.dumps(extract(game, json.loads(review_json)))


def load(db, time_class: Optional[str] = None, last: Optional[int] = None, workers: int = 0,
         progress=None) -> list[dict]:
    """Records for reviewed games (newest last), building the missing ones."""
    import json
    import os
    with db.connect() as c:
        c.executescript(SCHEMA)
        rows = c.execute(
            "SELECT g.*, r.created_at AS review_at, f.version AS f_version, f.review_at AS f_review_at "
            "FROM games g JOIN reviews r ON r.game_id = g.id LEFT JOIN game_facts f ON f.game_id = g.id "
            + ("WHERE g.time_class = ? " if time_class else "") + "ORDER BY g.end_time",
            (time_class,) if time_class else ()).fetchall()
    rows = [dict(r) for r in rows if r["user_color"] in ("white", "black")]
    if last:
        rows = rows[-last:]
    stale = [r for r in rows if r["f_version"] != VERSION or r["f_review_at"] != r["review_at"]]
    if stale:
        with db.connect() as c:
            reviews = {g["id"]: c.execute("SELECT data FROM reviews WHERE game_id = ?", (g["id"],)).fetchone()["data"]
                       for g in stale}
        jobs = [({k: g[k] for k in g if not k.startswith("f_")}, reviews[g["id"]]) for g in stale]
        workers = workers or (min(os.cpu_count() or 2, 12) if len(jobs) >= 40 else 1)
        built = []
        if workers > 1:
            try:
                with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
                    for k, res in enumerate(pool.map(_extract_job, jobs, chunksize=8)):
                        built.append(res)
                        if progress:
                            progress(k + 1, len(jobs))
            except BrokenProcessPool:  # e.g. Windows can't start workers from an interactive/stdin script
                built = []
                workers = 1
        if workers <= 1:
            for k, job in enumerate(jobs):
                built.append(_extract_job(job))
                if progress:
                    progress(k + 1, len(jobs))
        at = {g["id"]: g["review_at"] for g in stale}
        with db.connect() as c:
            c.executemany("INSERT INTO game_facts(game_id, version, review_at, data) VALUES(?, ?, ?, ?) "
                          "ON CONFLICT(game_id) DO UPDATE SET version = excluded.version, "
                          "review_at = excluded.review_at, data = excluded.data",
                          [(gid, VERSION, at[gid], data) for gid, data in built])
    with db.connect() as c:
        data = {r["game_id"]: r["data"] for r in c.execute("SELECT game_id, data FROM game_facts")}
    return [json.loads(data[r["id"]]) for r in rows if r["id"] in data]


# --------------------------------------------------------------------------- statistics

def z_two(k1: int, n1: int, k2: int, n2: int) -> float:
    """Two-proportion z statistic (positive: the first rate is higher)."""
    if not n1 or not n2:
        return 0.0
    p = (k1 + k2) / (n1 + n2)
    se = math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2))
    return 0.0 if se == 0 else (k1 / n1 - k2 / n2) / se


def z_one(k: float, n: int, p0: float) -> float:
    """z of an observed share k/n against an expected share p0."""
    if not n or p0 <= 0 or p0 >= 1:
        return 0.0
    return (k / n - p0) / math.sqrt(p0 * (1 - p0) / n)


def per100(k: int, n: int) -> Optional[float]:
    return round(100 * k / n, 1) if n else None


def _rates(moves: list[dict]) -> dict:
    n = len(moves)
    c = Counter(m["c"] for m in moves)
    accs = [m["acc"] for m in moves if m["acc"] is not None]
    return {
        "moves": n, "errors": c["mistake"] + c["blunder"], "blunders": c["blunder"], "mistakes": c["mistake"],
        "inaccuracies": c["inaccuracy"],
        "errors_100": per100(c["mistake"] + c["blunder"], n), "blunders_100": per100(c["blunder"], n),
        "accuracy": round(sum(accs) / len(accs), 1) if accs else None,
    }


def _split(moves: list[dict], key) -> dict:
    groups = defaultdict(lambda: {"me": [], "opp": []})
    for m in moves:
        k = key(m)
        if k is not None:
            groups[k]["me" if m["me"] else "opp"].append(m)
    return groups


def _compare(me: list[dict], opp: list[dict]) -> dict:
    a, b = _rates(me), _rates(opp)
    return {"me": a, "opp": b, "z": round(z_two(a["errors"], a["moves"], b["errors"], b["moves"]), 2)}


def _score(recs: list[dict]) -> float:
    return sum(1 if r["outcome"] == "win" else 0.5 if r["outcome"] == "draw" else 0 for r in recs)


def _fmt_clock(s: Optional[float]) -> str:
    if s is None:
        return "–"
    return f"{int(s // 60)}:{int(s % 60):02d}"


def clock_labels(base: Optional[float]) -> list[str]:
    if not base:
        cut = ["2/3", "1/3", "1/6", "1/12"]
        return [f"over {cut[0]} of the clock"] + [f"{cut[i + 1]}–{cut[i]}" for i in range(3)] + [f"under {cut[3]}"]
    t = [_fmt_clock(s * base) for s in CLOCK_SHARES]
    return [f"{t[0]}+"] + [f"{t[i + 1]}–{t[i]}" for i in range(3)] + [f"under {t[3]}"]


# --------------------------------------------------------------------------- aggregate

def aggregate(recs: list[dict]) -> dict:
    if not recs:
        return {"games": 0, "findings": []}
    moves = [m for r in recs for m in r["moves"]]
    mine = [m for m in moves if m["me"]]
    base = Counter(r["base"] for r in recs).most_common(1)[0][0]
    n = len(recs)
    out = {"games": n, "period": [recs[0]["end"], recs[-1]["end"]], "base": base,
           "classes": dict(Counter(r["class"] for r in recs))}

    # overview
    res = Counter(r["outcome"] for r in recs)
    accs = [r["acc"] for r in recs if r["acc"] is not None]
    oaccs = [r["opp_acc"] for r in recs if r["opp_acc"] is not None]
    elos = [r["elo"] for r in recs if r["elo"]]
    out["overview"] = {
        "wins": res["win"], "draws": res["draw"], "losses": res["loss"], "score": round(100 * _score(recs) / n, 1),
        "accuracy": round(sum(accs) / len(accs), 1) if accs else None,
        "opp_accuracy": round(sum(oaccs) / len(oaccs), 1) if oaccs else None,
        "elo_first": elos[0] if elos else None, "elo_last": elos[-1] if elos else None,
        "elo_min": min(elos) if elos else None, "elo_max": max(elos) if elos else None,
        "all": _compare(mine, [m for m in moves if not m["me"]]),
    }

    # phases, clock, time spent
    out["phases"] = {ph: _compare(g["me"], g["opp"]) for ph, g in _split(moves, lambda m: m["ph"]).items()}
    out["phases"] = {ph: out["phases"][ph] for ph in PHASES if ph in out["phases"]}
    labels = clock_labels(base)
    cb = _split(moves, lambda m: m["cb"])
    out["clock"] = [{"label": labels[i], **_compare(cb[i]["me"], cb[i]["opp"])} for i in range(len(labels)) if i in cb]
    tb = _split(moves, lambda m: m["tb"])
    out["spent"] = [{"label": SPENT[i][1], **_compare(tb[i]["me"], tb[i]["opp"])} for i in range(len(SPENT)) if i in tb]

    # openings: your first move as White; their first move and your reply as Black
    def opening_rows(key) -> list[dict]:
        groups = defaultdict(list)
        for r in recs:
            k = key(r)
            if k:
                groups[k].append(r)
        rows = []
        for k, rs in groups.items():
            op = [m for r in rs for m in r["moves"] if m["me"] and m["ph"] == "opening"]
            w10 = [r["win_after_opening"] for r in rs if r["win_after_opening"] is not None]
            c = Counter(r["outcome"] for r in rs)
            rows.append({"key": k, "games": len(rs), "wins": c["win"], "draws": c["draw"], "losses": c["loss"],
                         "score": round(100 * _score(rs) / len(rs), 1),
                         "win_after_opening": round(sum(w10) / len(w10), 1) if w10 else None,
                         "opening_errors_game": round(sum(1 for m in op if m["c"] in ERRORS) / len(rs), 2),
                         "ids": [r["id"] for r in rs][-5:]})
        return sorted(rows, key=lambda x: -x["games"])

    def move_line(r, plies):
        f = r["first"]
        if len(f) < plies:
            return None
        return " ".join((f"{i // 2 + 1}." if i % 2 == 0 else "") + s for i, s in enumerate(f[:plies]))

    out["openings"] = {
        "white": opening_rows(lambda r: move_line(r, 1) if r["color"] == "white" else None),
        "white_reply": opening_rows(lambda r: move_line(r, 2) if r["color"] == "white" else None),
        "black": opening_rows(lambda r: move_line(r, 2) if r["color"] == "black" else None),
        "white_family": opening_rows(lambda r: r["opening"]["family"] if r["color"] == "white" else None),
        "black_family": opening_rows(lambda r: r["opening"]["family"] if r["color"] == "black" else None),
    }

    # tactics, positional, human view: per 100 games, you vs your opponents
    def per_game(field) -> list[dict]:
        a = Counter(t for m in moves if m["me"] for t in m[field])
        b = Counter(t for m in moves if not m["me"] for t in m[field])
        return sorted(({"tag": t, "me": round(100 * a[t] / n, 1), "opp": round(100 * b[t] / n, 1),
                        "me_n": a[t], "opp_n": b[t],
                        "z": round(z_two(a[t], len(mine), b[t], len(moves) - len(mine)), 2)}
                       for t in set(a) | set(b)), key=lambda x: -x["me"])
    out["tactics"] = {"allowed": per_game("al"), "missed": per_game("mi"), "found": per_game("fo")}
    out["positional"] = per_game("po")
    out["human"] = per_game("h")
    out["leela"] = leela_summary(moves, n)
    if out["leela"]:
        out["leela"]["games"] = sum(1 for r in recs if any(m.get("li") is not None for m in r["moves"]))

    # conversion and time
    opp_had = [r for r in recs if r["min_win"] <= 100 - WINNING]  # the opponent was clearly winning
    opp_conv = sum(1 for r in opp_had if r["outcome"] == "loss")
    had = [r for r in recs if r["max_win"] >= WINNING]
    lost_from_winning = [r for r in had if r["outcome"] != "win"]
    bad_spot = [r for r in recs if r["min_win"] <= LOSING]
    thrown = [r["thrown"] for r in lost_from_winning if r["thrown"]]
    low = CLOCK_SHARES[2] * base if base else None
    out["conversion"] = {
        "winning_games": len(had), "converted": len(had) - len(lost_from_winning),
        "converted_pct": per100(len(had) - len(lost_from_winning), len(had)),
        "opp_winning_games": len(opp_had), "opp_converted_pct": per100(opp_conv, len(opp_had)),
        "z": round(z_two(len(had) - len(lost_from_winning), len(had), opp_conv, len(opp_had)), 2),
        "thrown": len(lost_from_winning), "thrown_draw": sum(1 for r in lost_from_winning if r["outcome"] == "draw"),
        "thrown_by_phase": dict(Counter(t["ph"] for t in thrown)),
        "thrown_low_clock": sum(1 for t in thrown if low and t["clk"] is not None and t["clk"] < low),
        "thrown_ids": [r["id"] for r in lost_from_winning][-8:],
        "losing_games": len(bad_spot), "saved": sum(1 for r in bad_spot if r["outcome"] != "loss"),
        "saved_pct": per100(sum(1 for r in bad_spot if r["outcome"] != "loss"), len(bad_spot)),
    }
    timeouts = [r for r in recs if "time" in (r["termination"] or "").lower()]  # also "Time forfeit" from PGN files
    lost_on_time = [r for r in timeouts if r["outcome"] == "loss"]
    won_on_time = [r for r in timeouts if r["outcome"] == "win"]

    def clock_at(move_no, me_side):
        vals = []
        for r in recs:
            for m in r["moves"]:
                if m["me"] == me_side and m["n"] == move_no and m["clk"] is not None:
                    vals.append(m["clk"])
                    break
        return (round(sum(vals) / len(vals), 1), len(vals)) if vals else (None, 0)
    out["time"] = {
        "lost_on_time": len(lost_on_time), "won_on_time": len(won_on_time),
        "lost_on_time_not_losing": sum(1 for r in lost_on_time if r["final_win"] >= 40),
        "clock_at": [{"move": k, "me": clock_at(k, True)[0], "opp": clock_at(k, False)[0], "games": clock_at(k, True)[1]}
                     for k in (10, 20, 30, 40)],
        "low_clock_games": sum(1 for r in recs if any(m["me"] and m["cb"] == len(CLOCK_SHARES) for m in r["moves"])),
        "low_clock_games_opp": sum(1 for r in recs if any(not m["me"] and m["cb"] == len(CLOCK_SHARES) for m in r["moves"])),
    }

    # trend: blocks of games in time order
    size = max(10, n // 8)
    starts = list(range(0, n, size))
    if len(starts) > 1 and n - starts[-1] < size // 2:
        starts.pop()
    trend = []
    for j, i in enumerate(starts):
        block = recs[i:starts[j + 1] if j + 1 < len(starts) else n]
        bm = [m for r in block for m in r["moves"] if m["me"]]
        e = [r["elo"] for r in block if r["elo"]]
        a = [r["acc"] for r in block if r["acc"] is not None]
        trend.append({"from": block[0]["end"], "to": block[-1]["end"], "games": len(block),
                      "score": round(100 * _score(block) / len(block), 1),
                      "elo": round(sum(e) / len(e)) if e else None,
                      "accuracy": round(sum(a) / len(a), 1) if a else None,
                      "blunders_game": round(sum(1 for m in bm if m["c"] == "blunder") / len(block), 2)})
    out["trend"] = trend
    out["findings"] = findings(out, recs)
    return out


def leela_summary(moves: list[dict], n: int) -> Optional[dict]:
    """Intuition vs calculation, you vs opponents (only moves Leela has seen)."""
    seen = [m for m in moves if m.get("li") is not None]
    if not seen:
        return None
    out = {}
    for side, key in ((True, "me"), (False, "opp")):
        ms = [m for m in seen if m["me"] == side]
        errs = [m for m in ms if m["c"] in ERRORS]
        tags = Counter(t for m in errs for t in m["lz"])
        out[key] = {
            "moves": len(ms), "instinct": sum(1 for m in ms if m["li"]),
            "instinct_pct": per100(sum(1 for m in ms if m["li"]), len(ms)),
            "errors": len(errs), **{t: tags[t] for t in ("lapse", "pattern", "calculation", "trap")},
            **{f"{t}_pct": per100(tags[t], len(errs)) for t in ("lapse", "pattern", "calculation", "trap")},
            "calculated": sum(1 for m in ms if "calculated" in m["lz"]),
        }
        out[key]["by_phase"] = {ph: per100(sum(1 for m in ms if m["ph"] == ph and m["li"]),
                                           sum(1 for m in ms if m["ph"] == ph)) for ph in PHASES}
    a, b = out["me"], out["opp"]
    out["z_instinct"] = round(z_two(a["instinct"], a["moves"], b["instinct"], b["moves"]), 2)
    for t in ("lapse", "pattern", "calculation", "trap"):
        out[f"z_{t}"] = round(z_two(a[t], a["errors"], b[t], b["errors"]), 2)
    return out


# --------------------------------------------------------------------------- findings

def _times(a: float, b: float) -> str:
    """'13% more' / '1.6× as many' / '20% fewer'"""
    if not b:
        return "more"
    r = a / b
    if r >= 1.5:
        return f"{r:.1f}× as many"
    return f"{100 * (r - 1):.0f}% more" if r >= 1 else f"{100 * (1 - r):.0f}% fewer"


def findings(agg: dict, recs: list[dict]) -> list[dict]:
    """Plain statements backed by a clear difference. kind: weakness | strength | info.
    title and short are the plain-word card on the Progress page; practice (if any) is what to train for it."""
    out = []

    def cmp(label, c, where, title):
        a, b, z = c["me"], c["opp"], c["z"]
        if min(a["moves"], b["moves"]) < MIN_MOVES or abs(z) < Z_MIN:
            return
        out.append({
            "kind": "weakness" if z > 0 else "strength", "area": label, "z": z,
            "title": title, "practice": None if label == "opening" else {"kind": "safety"},
            "short": f"{where} you go wrong {a['errors_100']} times in 100 moves. Your opponents: {b['errors_100']}.",
            "text": f"{where} you make {_times(a['errors_100'], b['errors_100'])} mistakes and blunders "
                    f"{'as' if '×' in _times(a['errors_100'], b['errors_100']) else 'than'} your "
                    f"opponents: {a['errors_100']} vs {b['errors_100']} per 100 moves "
                    f"({a['moves']:,} of your moves, {b['moves']:,} of theirs)."})

    for ph, c in agg["phases"].items():
        cmp(ph, c, {"opening": "In the opening (moves 1–12)", "middlegame": "In the middlegame",
                    "endgame": "In endgames"}[ph],
            {"opening": "The opening", "middlegame": "The middlegame", "endgame": "Endgames"}[ph])
    for row in agg["clock"]:
        cmp("clock", row, f"With {row['label']} on your clock", f"Playing with {row['label']} left")
    for row in agg["spent"]:
        cmp("time spent", row, f"On moves played in {row['label']}",
            "Slow down on quick moves" if row["z"] > 0 and row["label"] in ("under 1s", "1–3s") else f"Moves played in {row['label']}")

    # openings against your overall score
    n, overall = len(recs), _score(recs) / len(recs)
    for side, key, what in (("white", "white_reply", "As White in"), ("black", "black", "As Black in"),
                            ("white", "white_family", "As White in the"), ("black", "black_family", "As Black in the")):
        for row in agg["openings"][key]:
            if row["games"] < MIN_GAMES:
                continue
            z = z_one(row["score"] / 100 * row["games"], row["games"], overall)
            if abs(z) >= Z_MIN:
                out.append({"kind": "strength" if z > 0 else "weakness", "area": "openings", "z": round(z, 2),
                            "title": f"{what} {row['key']}", "practice": None,
                            "short": f"You score {row['score']:.0f}% over {row['games']} games, against {100 * overall:.0f}% overall.",
                            "text": f"{what} {row['key']} you score {row['score']:.0f}% over {row['games']} games "
                                    f"(+{row['wins']} ={row['draws']} -{row['losses']}), against {100 * overall:.0f}% overall."})

    # tactics and positional facts, you vs opponents
    names = {"hanging": "pieces left hanging", "fork": "forks", "pin": "pins", "skewer": "skewers",
             "discovered": "discovered attacks", "mate-threat": "mate threats", "back-rank": "back-rank threats",
             "free-capture": "free material", "sacrifice": "sacrifices", "trapped": "trapped pieces",
             "king-safety": "king-safety damage", "king-attack": "king attacks", "structure": "pawn-structure damage",
             "development": "development lag", "activity": "loss of piece activity",
             "easy-miss": "easy misses", "hard": "hard-to-find moves", "unusual": "unusual mistakes", "natural": "natural mistakes"}
    allowed_text = {"hanging": "You leave pieces hanging", "free-capture": "Your mistakes give away material for free",
                    "sacrifice": "Your mistakes are punished by a sacrifice"}
    for field in ("allowed", "missed"):
        for row in agg["tactics"][field]:
            if row["me_n"] + row["opp_n"] >= 30 and abs(row["z"]) >= Z_MIN:
                more = "more" if row["z"] > 0 else "less"
                if field == "allowed":
                    lead = allowed_text.get(row["tag"], f"Your mistakes allow {names.get(row['tag'], row['tag'])}")
                else:
                    lead = f"You miss {names.get(row['tag'], row['tag'])}"
                out.append({"kind": "weakness" if row["z"] > 0 else "strength", "area": "tactics", "z": row["z"],
                            "title": (names[row["tag"]].capitalize() + ("" if row["tag"] == "hanging" else " against you")
                                      if field == "allowed" else f"Spotting {names[row['tag']]}"),
                            "short": f"{lead} {row['me']:.0f} times per 100 games. Your opponents: {row['opp']:.0f}.",
                            "practice": {"kind": "safety"} if row["tag"] == "hanging" else {"theme": row["tag"]},
                            "text": f"{lead} {more} often than your opponents",
                            "detail": f"{row['me']} vs {row['opp']} per 100 games"})
    for row in agg["positional"]:
        if row["me_n"] + row["opp_n"] >= 30 and abs(row["z"]) >= Z_MIN:
            out.append({"kind": "weakness" if row["z"] > 0 else "strength", "area": "positional", "z": row["z"],
                        "title": names[row["tag"]].capitalize(), "practice": None,
                        "short": f"Your mistakes lead to this {row['me']:.0f} times per 100 games. "
                                 f"Your opponents' mistakes: {row['opp']:.0f}.",
                        "text": f"Your mistakes lead to {names.get(row['tag'], row['tag'])} "
                                f"{'more' if row['z'] > 0 else 'less'} often than your opponents'",
                        "detail": f"{row['me']} vs {row['opp']} per 100 games"})
    for row in agg["human"]:
        if row["tag"] in ("easy-miss", "unusual") and row["me_n"] + row["opp_n"] >= 30 and abs(row["z"]) >= Z_MIN:
            out.append({"kind": "weakness" if row["z"] > 0 else "strength", "area": "human view", "z": row["z"],
                        "title": {"easy-miss": "Moves you can find", "unusual": "Moves few others would play"}[row["tag"]],
                        "short": {"easy-miss": "You miss moves most players at your rating find",
                                  "unusual": "You make mistakes that players at your rating rarely make"}[row["tag"]]
                                 + f": {row['me']:.0f} times per 100 games. Your opponents: {row['opp']:.0f}.",
                        "practice": {"theme": "mine"},
                        "text": f"You make {names[row['tag']]} {'more' if row['z'] > 0 else 'less'} often than "
                                f"your opponents (Maia-2)",
                        "detail": f"{row['me']} vs {row['opp']} per 100 games"})
    lz = agg.get("leela")
    if lz and min(lz["me"]["errors"], lz["opp"]["errors"]) >= 50:
        a, b = lz["me"], lz["opp"]
        what = {"lapse": ("are lapses: most players at your rating find the right move there",
                          "Not a knowledge gap: attention or time"),
                "pattern": ("are patterns a strong player sees at a glance, but most players at your rating don't",
                            "Study and puzzles train exactly these"),
                "calculation": ("needed calculation (not visible at a glance even to Leela)", ""),
                "trap": ("were natural-looking moves that only calculation refutes",
                         "A blunder check (what does the opponent answer?) catches these")}
        for t, (text, tip) in what.items():
            z = lz[f"z_{t}"]
            if abs(z) >= Z_MIN:
                out.append({"kind": "weakness" if z > 0 else "strength", "area": "intuition", "z": z, "practice": {"kind": "safety"} if t == "trap" else {"theme": "mine"},
                            "title": {"lapse": "Moves you know", "pattern": "Patterns to learn", "calculation": "Calculating ahead",
                                      "trap": "Natural moves that fail"}[t],
                            "text": f"{a[f'{t}_pct']:.0f}% of your mistakes and blunders {text}, against "
                                    f"{b[f'{t}_pct']:.0f}% of your opponents'." + (f" {tip}." if tip and z > 0 else "")})
    if lz and min(lz["me"]["moves"], lz["opp"]["moves"]) >= MIN_MOVES and abs(lz["z_instinct"]) >= Z_MIN:
        a, b = lz["me"], lz["opp"]
        out.append({"kind": "strength" if lz["z_instinct"] > 0 else "weakness", "area": "intuition", "z": lz["z_instinct"],
                    "title": "Your first instinct", "practice": None,
                    "text": f"Your move matches a strong player's first instinct (Leela's network) "
                            f"{a['instinct_pct']:.0f}% of the time, your opponents' {b['instinct_pct']:.0f}%."})
    for f in out:
        if "detail" in f:
            f["text"] = f"{f['text']}: {f['detail']}."
    out.sort(key=lambda f: -abs(f["z"]))

    # facts worth knowing whatever the baseline
    conv = agg["conversion"]
    if conv["winning_games"] >= MIN_GAMES:
        ph = ", ".join(f"{v} in the {k}" for k, v in sorted(conv["thrown_by_phase"].items(), key=lambda x: -x[1]))
        out.append({"kind": "info", "area": "conversion", "z": 0, "title": "Winning won games", "practice": None,
                    "short": f"You won {conv['converted']} of the {conv['winning_games']} games where you were clearly ahead "
                             f"({conv['converted_pct']:.0f}%). Your opponents won {conv['opp_converted_pct']:.0f}% of theirs.",
                    "text": f"You were clearly winning (85%+ winning chances) in {conv['winning_games']} games and "
                            f"won {conv['converted']} ({conv['converted_pct']:.0f}%; your opponents converted "
                            f"{conv['opp_converted_pct']:.0f}% of theirs). Of the {conv['thrown']} you let go"
                            + (f", the win slipped {ph}" if ph else "")
                            + (f"; {conv['thrown_low_clock']} with under {clock_labels(agg['base'])[-1].split()[-1]} left."
                               if conv["thrown_low_clock"] else ".")})
    t = agg["time"]
    if t["lost_on_time"]:
        out.append({"kind": "info", "area": "clock", "z": 0, "title": "Losing on time", "practice": None,
                    "text": f"You lost {t['lost_on_time']} games on time ({t['lost_on_time_not_losing']} of them in a "
                            f"position that was not lost), and won {t['won_on_time']} on time."})
    at = [c for c in t["clock_at"] if c["me"] is not None and c["games"] >= MIN_GAMES]
    if at:
        c = max(at, key=lambda c: c["move"] if c["games"] >= n / 3 else 0)
        out.append({"kind": "info", "area": "clock", "z": 0, "title": f"Your clock at move {c['move']}", "practice": None,
                    "text": f"At move {c['move']} you have {_fmt_clock(c['me'])} left on average, your opponents "
                            f"{_fmt_clock(c['opp'])} ({c['games']} games got that far)."})
    return out


def report(db, time_class: Optional[str] = "blitz", last: Optional[int] = None, progress=None) -> dict:
    t = time.time()
    recs = load(db, time_class, last, progress=progress)
    agg = aggregate(recs)
    agg["time_class"], agg["last"], agg["seconds"] = time_class, last, round(time.time() - t, 1)
    return agg
