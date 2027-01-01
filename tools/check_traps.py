"""Check a trap collection (chessreview/traps/<pack>.pgn) and store Stockfish's view of its positions.

    python tools/check_traps.py traps-ponziani-white [--time 0.15] [--workers 1] [--redo]      or: all
    python tools/check_traps.py all --freq big.pickle      count its positions in real games (from find_traps.py count)
"""
from __future__ import annotations

import argparse
import json
import pickle
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_course import analyse  # noqa: E402
from chessreview import course as C, traps as T  # noqa: E402


def write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=0, sort_keys=True), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pack")
    ap.add_argument("--time", type=float, default=0.15, help="seconds per position")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--redo", action="store_true")
    ap.add_argument("--freq", help="the file of find_traps.py count")
    ap.add_argument("--quiet", action="store_true", help="only what is wrong")
    args = ap.parse_args()
    ids = list(C.TRAPS) if args.pack == "all" else [args.pack]
    if args.freq:
        from find_traps import positions
        data = pickle.loads(Path(args.freq).read_bytes())
        games = positions(data["tree"])
    wrong = 0
    for pid in ids:
        path = T.DIR / f"{pid}.evals.json"
        evals = {} if args.redo or not path.exists() else json.loads(path.read_text(encoding="utf-8"))
        C._load.cache_clear()
        nodes = C.load(pid)["nodes"]
        todo = [k for k in nodes if k not in evals]
        if todo:
            fens = {k: nodes[k]["fen"] for k in todo}
            with ThreadPoolExecutor(args.workers) as ex:
                list(ex.map(lambda ks: analyse(ks, fens, evals, args.time), [todo[i::args.workers] for i in range(args.workers)]))
        write(path, {k: v for k, v in evals.items() if k in nodes})
        if args.freq:
            write(T.DIR / f"{pid}.freq.json", {"source": f"Lichess, {min(data['months'])} to {max(data['months'])}", "read": data["games"],
                                               "games": max(games.get(k, {"games": 0})["games"] for k, _ in C.start_keys(C.load(pid))),
                                               "positions": {k: games[k]["games"] for k in sorted(nodes) if k in games},
                                               "moves": {f"{k} {san}": games[k]["moves"].get(san, 0) for k in sorted(nodes) if k in games
                                                         for san in nodes[k]["moves"]}})
        C._load.cache_clear()
        pack = C.load(pid)
        bad = T.problems(pack)
        wrong += len(bad)
        print(f"\n{pid}: {len(pack['lines'])} traps, {len(todo)} new positions, {len(bad)} problems")
        for b in bad:
            print("  !", b)
        if not args.quiet:
            for lid in pack["order"]:
                if t := pack["lines"][lid].get("trap"):
                    slip = pack["lines"][lid]["moves"][t["slip"]]
                    print(f"  {t['worst']:+5.2f} {t['risk']:6} wins {t['win']:+5.1f}  falls {str(t['falls']) + '%' if t['falls'] is not None else '-':>4} "
                          f"of {t['games']:<7} {lid:30} {slip['number']}{'.' if slip['color'] == 'white' else '...'}{t['san']}  (best {t['best']} {t['best_score']:+}, "
                          f"best way out: move {t['escape']['number']} {t['escape']['san']})")
        for ref in pack["meta"].get("also", []):
            cid, lid = ref.split("/")
            c = C.load(cid)
            if lid not in c["lines"] or not T.rate(c["lines"][lid], c["evals"], c["freq"], c["me"]):
                wrong += 1
                print(f"  ! also: {ref} is not a trap line of that course")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
