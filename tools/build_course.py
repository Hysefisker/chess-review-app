"""Check an opening course and store Stockfish's view of every position in it.

    python tools/build_course.py tennison [--time 1.0] [--workers 4] [--check] [--redo]

Writes chessreview/courses/<course>.evals.json (only positions not in it yet, unless --redo), then reports:
- positions where drilled lines ask for different moves from you (must be fixed: a drill needs one answer)
- your moves that lose more than --warn pawns against Stockfish's best (worth a second look)
- opponent moves marked ? or ?? automatically
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import chess
import chess.engine

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from chessreview import course as C  # noqa: E402
from chessreview.engine import find_stockfish  # noqa: E402


def analyse(keys: list[str], fens: dict[str, str], evals: dict, seconds: float) -> None:
    eng = chess.engine.SimpleEngine.popen_uci(find_stockfish())
    eng.configure({"Threads": 1, "Hash": 256})
    try:
        for k in keys:
            board = chess.Board(fens[k])
            if board.is_checkmate():
                evals[k] = {"cp": None, "mate": -1 if board.turn == chess.WHITE else 1, "best": None, "depth": 0}
            elif board.is_game_over():
                evals[k] = {"cp": 0, "mate": None, "best": None, "depth": 0}
            else:
                info = eng.analyse(board, chess.engine.Limit(time=seconds))
                sc = info["score"].white()
                evals[k] = {"cp": sc.score(), "mate": sc.mate(), "best": board.san(info["pv"][0]), "depth": info.get("depth")}
    finally:
        eng.quit()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("course")
    ap.add_argument("--time", type=float, default=1.0, help="seconds per position")
    ap.add_argument("--workers", type=int, default=4, help="Stockfish processes, one core each")
    ap.add_argument("--check", action="store_true", help="only report, don't analyse new positions")
    ap.add_argument("--redo", action="store_true")
    ap.add_argument("--warn", type=float, default=0.4)
    args = ap.parse_args()

    meta = C.COURSES[args.course]
    path = C.COURSE_DIR / meta["file"].replace(".pgn", ".evals.json")
    evals = {} if args.redo or not path.exists() else json.loads(path.read_text(encoding="utf-8"))
    C._load.cache_clear()
    course = C.load(args.course)
    todo = [k for k in course["nodes"] if k not in evals]
    print(f"{len(course['lines'])} lines, {len(course['nodes'])} positions, {len(todo)} to analyse")
    if todo and not args.check:
        fens = {k: course["nodes"][k]["fen"] for k in todo}
        parts = [todo[i::args.workers] for i in range(args.workers)]
        with ThreadPoolExecutor(args.workers) as ex:
            list(ex.map(lambda ks: analyse(ks, fens, evals, args.time), parts))
        path.write_text(json.dumps(evals, indent=0, sort_keys=True), encoding="utf-8")
    # drop positions no longer in the course
    stale = [k for k in evals if k not in course["nodes"]]
    if stale:
        for k in stale:
            del evals[k]
        path.write_text(json.dumps(evals, indent=0, sort_keys=True), encoding="utf-8")

    C._load.cache_clear()
    course = C.load(args.course)
    bad = C.conflicts(course)
    print(f"\nConflicts (must fix): {len(bad)}")
    for b in bad:
        print("  ", b)
    print(f"\nYour moves losing > {args.warn}:")
    seen = set()
    for lid in course["order"]:
        ln = course["lines"][lid]
        for i, m in enumerate(ln["moves"]):
            if m["mine"] and m["loss"] is not None and m["loss"] > args.warn and (m["key_before"], m["san"]) not in seen:
                seen.add((m["key_before"], m["san"]))
                print(f"   {lid:22} {C.move_text(ln['moves'][:i + 1])}  loss {m['loss']}  best {m['best']}"
                      f"{'  (lesson only)' if not ln['drill'] else ''}")
    print("\nOpponent moves marked automatically:")
    seen = set()
    for lid in course["order"]:
        ln = course["lines"][lid]
        for i, m in enumerate(ln["moves"]):
            if not m["mine"] and m["nags"] in ("?", "??") and (m["key_before"], m["san"]) not in seen:
                seen.add((m["key_before"], m["san"]))
                print(f"   {lid:22} {C.move_text(ln['moves'][:i + 1])}{m['nags']}  loss {m['loss']}  best {m['best']}")


if __name__ == "__main__":
    main()
