"""Find opening traps in real games: moves that many players choose and that lose.

    pip install zstandard
    python tools/find_traps.py count OUT.pickle 2026-10 2026-11 [--minutes 6]     moves of the first 12 moves, from Lichess
    python tools/find_traps.py search OUT.pickle OUT.json [--nodes 60000]         Stockfish looks for the popular mistakes

A row of OUT.json is a position where the side to move often goes wrong: how many games reached it, the losing moves with
their share, the best move, and Stockfish's score before and after (pawns, from the view of the side that sets the trap).
"""
from __future__ import annotations

import argparse
import io
import json
import pickle
import re
import sys
import time
import urllib.request
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import chess
import chess.engine

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from chessreview.engine import find_stockfish  # noqa: E402

URL = "https://database.lichess.org/standard/lichess_db_standard_rated_{}.pgn.zst"
NOISE = re.compile(r"\{[^}]*\}|\d+\.+|[?!+#]+")
PLIES = 24
GROW = 8         # a move order is followed further only after so many games
SEEN = 400       # positions with fewer games say too little
RARE = "e4 e5 Nf3 Nc6 c3".split()     # an opening to look at more closely, because few people play it
RARE_GROW, RARE_SEEN = 2, 25
SHARE = 0.05     # a mistake that at least this many of the players make
WIN, LOSS = 1.0, 1.2     # it leaves the trapper this far ahead, and costs at least this much


def count_month(month: str, minutes: float) -> tuple[int, list]:
    """A tree of moves: [games, {move: subtree}]."""
    import zstandard
    root, total, end = [0, {}], 0, time.time() + 60 * minutes
    with urllib.request.urlopen(URL.format(month), timeout=60) as r:
        for line in io.BufferedReader(zstandard.ZstdDecompressor(max_window_size=2**31).stream_reader(r), 1 << 20):
            if not line.startswith(b"1. "):
                continue
            total += 1
            if total % 1000 == 0 and time.time() > end:
                break
            node, sans = root, NOISE.sub(" ", line[:2400].decode()).split()[:PLIES]
            grow = RARE_GROW if sans[:len(RARE)] == RARE else GROW
            for san in sans:
                node[0] += 1
                if node[0] < grow:
                    break
                node = node[1].setdefault(san, [0, {}])
            else:
                node[0] += 1
    return total, root


def positions(tree: list) -> dict[str, dict]:
    """The tree as positions, so that different move orders count together."""
    out: dict[str, dict] = {}

    def walk(node, board, path):
        rare = path[:len(RARE)] == RARE
        if node[0] < (RARE_GROW if rare else GROW):
            return
        k = board.epd()
        p = out.setdefault(k, {"games": 0, "moves": {}, "path": path, "best_path": 0, "rare": rare})
        p["rare"] |= rare
        p["games"] += node[0]
        if node[0] > p["best_path"]:
            p["path"], p["best_path"] = path, node[0]
        for san, kid in node[1].items():
            if kid[0] < (1 if rare else 3):
                continue
            try:
                mv = board.parse_san(san)
            except ValueError:      # the result
                continue
            name = board.san(mv)
            p["moves"][name] = p["moves"].get(name, 0) + kid[0]
            board.push(mv)
            walk(kid, board, path + [name])
            board.pop()
    walk(tree, chess.Board(), [])
    return out


def look(jobs: list[str], nodes: int) -> dict[str, dict]:
    eng = chess.engine.SimpleEngine.popen_uci(find_stockfish())
    eng.configure({"Threads": 1, "Hash": 128})
    out = {}
    for k in jobs:
        b = chess.Board(k + " 0 1")
        if b.is_game_over():
            out[k] = {"v": (-100 if b.turn else 100) if b.is_checkmate() else 0, "best": None}
            continue
        i = eng.analyse(b, chess.engine.Limit(nodes=nodes))
        s = i["score"].white()
        v = s.score() / 100 if s.mate() is None else (100 if s.mate() > 0 else -100)
        out[k] = {"v": v, "best": b.san(i["pv"][0]), "pv": b.variation_san(i["pv"][:8])}
    eng.quit()
    return out


def look_all(keys: list[str], nodes: int, workers: int) -> dict:
    size, out, t = 400, {}, time.time()
    with ProcessPoolExecutor(workers) as ex:
        parts = [keys[i:i + size] for i in range(0, len(keys), size)]
        for n, got in enumerate(ex.map(look, parts, [nodes] * len(parts)), 1):
            out |= got
            if n % 20 == 0:
                print(f"  {len(out):,} of {len(keys):,} after {time.time() - t:.0f} s", flush=True)
    return out


def after(k: str, san: str) -> str:
    b = chess.Board(k + " 0 1")
    b.push_san(san)
    return b.epd()


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("count")
    a.add_argument("out")
    a.add_argument("months", nargs="+")
    a.add_argument("--minutes", type=float, default=6)
    b = sub.add_parser("search")
    b.add_argument("tree")
    b.add_argument("out")
    b.add_argument("--nodes", type=int, default=40_000)
    b.add_argument("--deep", type=int, default=600_000)
    b.add_argument("--workers", type=int, default=4)
    c = sub.add_parser("freq", help="<course>.freq.json of an opening course from the same count")
    c.add_argument("tree")
    c.add_argument("course")
    args = ap.parse_args()
    if args.cmd == "freq":
        from chessreview import course as C
        data = pickle.loads(Path(args.tree).read_bytes())
        course, games = C.load(args.course), positions(data["tree"])
        out = {"source": f"Lichess, {min(data['months'])} to {max(data['months'])}", "read": data["games"],
               "games": sum(games[k]["games"] for k, _ in C.start_keys(course) if k in games),
               "positions": {k: games[k]["games"] for k in sorted(course["nodes"]) if k in games}}
        (C.COURSE_DIR / f"{args.course}.freq.json").write_text(json.dumps(out, indent=0), encoding="utf-8")
        print(out["games"], "games")
        return
    if args.cmd == "count":
        sys.setrecursionlimit(10_000)
        with ProcessPoolExecutor(4) as ex:
            got = list(ex.map(count_month, args.months, [args.minutes] * len(args.months)))

        def join(x, y):
            x[0] += y[0]
            for san, kid in y[1].items():
                if san in x[1]:
                    join(x[1][san], kid)
                else:
                    x[1][san] = kid
        root = got[0][1]
        for _, t in got[1:]:
            join(root, t)
        Path(args.out).write_bytes(pickle.dumps({"games": sum(n for n, _ in got), "months": args.months, "tree": root}))
        print(f"{sum(n for n, _ in got):,} games")
        return
    data = pickle.loads(Path(args.tree).read_bytes())
    pos = positions(data["tree"])
    asked = {k: p for k, p in pos.items() if p["games"] >= (RARE_SEEN if p["rare"] else SEEN) and len(p["path"]) >= 3}
    need = {k for k in asked}
    popular = {}
    for k, p in asked.items():
        popular[k] = [san for san, n in p["moves"].items() if n >= SHARE * p["games"] and n >= 3]
        need |= {after(k, san) for san in popular[k]}
    print(f"{data['games']:,} games, {len(pos):,} positions, {len(asked):,} common ones, {len(need):,} to look at", flush=True)
    ev = look_all(sorted(need), args.nodes, args.workers)

    def bad(k, ev):
        sign = -1 if " w " in k else 1       # the trapper is the side not to move
        out = []
        for san in popular[k]:
            a = after(k, san)
            if a in ev and sign * ev[a]["v"] >= WIN and sign * (ev[a]["v"] - ev[k]["v"]) >= LOSS:
                out.append(san)
        return out
    rows = {k: b for k in asked if (b := bad(k, ev))}
    again = sorted({k for k in rows} | {after(k, s) for k, ss in rows.items() for s in ss})
    print(f"{len(rows):,} positions with a popular mistake, looking deeper", flush=True)
    ev |= look_all(again, args.deep, args.workers)
    out = []
    for k in rows:
        p, sign = pos[k], -1 if " w " in k else 1
        if not (b := bad(k, ev)):
            continue
        out.append({"path": p["path"], "key": k, "trapper": "black" if " w " in k else "white", "games": p["games"],
                    "before": round(sign * ev[k]["v"], 2), "best": ev[k]["best"],
                    "slips": [{"san": s, "share": round(p["moves"][s] / p["games"], 3), "games": p["moves"][s],
                               "after": round(sign * ev[a := after(k, s)]["v"], 2), "punish": ev[a].get("pv")}
                              for s in sorted(b, key=lambda s: -p["moves"][s])]})
    out.sort(key=lambda r: -sum(s["games"] for s in r["slips"]))
    Path(args.out).write_text(json.dumps({"games": data["games"], "months": data["months"], "rows": out}, indent=0), encoding="utf-8")
    print(f"{len(out):,} traps")


if __name__ == "__main__":
    main()
