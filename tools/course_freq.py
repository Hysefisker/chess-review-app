"""Count how often each position of the opening courses was reached in real games on Lichess.

    pip install zstandard
    python tools/course_freq.py all 2026-08 2026-09 2026-10 2026-11 [--minutes 4]      (or: ruy-lopez,sicilian ...)

Streams the start of each month from database.lichess.org (public domain, nothing is saved but the counts) for
--minutes, all months at once, and writes chessreview/courses/<course>.freq.json: games per course position.
Also prints Black's common moves that the course doesn't have.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import sys
import time
import urllib.request
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import chess

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from chessreview import course as C  # noqa: E402

URL = "https://database.lichess.org/standard/lichess_db_standard_rated_{}.pgn.zst"
NOISE = re.compile(r"\{[^}]*\}|\d+\.+|[?!+#]+")
PLIES = 31


class Walk:
    """Positions after moves, remembered, so that a move seen before costs a dictionary lookup."""

    def __init__(self) -> None:
        self.start = C.key(chess.Board())
        self.next: dict[tuple[str, str], str | None] = {}

    def step(self, k: str, san: str) -> str | None:
        at = (k, san)
        if at not in self.next:
            b = chess.Board(k + " 0 1")
            try:
                b.push_san(san)
                self.next[at] = C.key(b)
            except ValueError:   # the result, or a line cut short
                self.next[at] = None
            if len(self.next) > 3_000_000:
                self.next.clear()
                return self.step(k, san)
        return self.next[at]


def count_month(ids: list[str], month: str, minutes: float) -> tuple[int, dict]:
    import zstandard
    courses = {cid: C.load(cid) for cid in ids}
    starts = {cid: set(C.start_keys(c)) for cid, c in courses.items()}
    known = {cid: {k: {san.rstrip("+#") for san in n["moves"]} for k, n in c["nodes"].items()} for cid, c in courses.items()}
    mine = {cid: " w " if c["me"] == chess.WHITE else " b " for cid, c in courses.items()}
    last = max(p for s in starts.values() for _, p in s)
    out = {cid: [0, Counter(), Counter()] for cid in ids}
    total, walk, end = 0, Walk(), time.time() + 60 * minutes
    with urllib.request.urlopen(URL.format(month), timeout=60) as r:
        for line in io.BufferedReader(zstandard.ZstdDecompressor(max_window_size=2**31).stream_reader(r), 1 << 20):
            if not line.startswith(b"1. "):
                continue
            total += 1
            if total % 1000 == 0 and time.time() > end:
                break
            sans = NOISE.sub(" ", line[:3000].decode()).split()[:PLIES]
            path, k = [walk.start], walk.start
            for san in sans[:last]:
                if (k := walk.step(k, san)) is None:
                    break
                path.append(k)
            hit = [cid for cid in ids if any((p, i) in starts[cid] for i, p in enumerate(path))]
            if not hit:
                continue
            for san in sans[len(path) - 1:] if k else ():
                if (k := walk.step(k, san)) is None:
                    break
                path.append(k)
            for cid in hit:
                nodes, o = known[cid], out[cid]
                o[0] += 1
                o[1].update({p for p in path if p in nodes})
                begun = False
                for i, p in enumerate(path):
                    begun = begun or (p, i) in starts[cid]
                    if begun and p not in nodes:
                        break
                    if begun and i < len(sans) and mine[cid] not in p and nodes[p] and sans[i] not in nodes[p] \
                            and i + 1 < len(path) and path[i + 1] not in nodes:
                        o[2][(p, sans[i])] += 1
    return total, out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("courses", help="course ids with commas between them, or all")
    ap.add_argument("months", nargs="+", help="e.g. 2026-06")
    ap.add_argument("--minutes", type=float, default=4)
    args = ap.parse_args()
    ids = list(C.COURSES) if args.courses == "all" else args.courses.split(",")
    with ProcessPoolExecutor(min(4, len(args.months))) as ex:
        parts = list(ex.map(count_month, [ids] * len(args.months), args.months, [args.minutes] * len(args.months)))
    total = sum(p[0] for p in parts)
    for m, p in zip(args.months, parts):
        print(f"{m}: {p[0]:,} games read")
    for cid in ids:
        course = C.load(cid)
        games = sum(p[1][cid][0] for p in parts)
        positions, other = (sum((p[1][cid][i] for p in parts), Counter()) for i in (1, 2))
        out = {"source": f"Lichess, {min(args.months)} to {max(args.months)}", "read": total, "games": games,
               "positions": dict(sorted(positions.items()))}
        path = C.COURSE_DIR / course["meta"]["file"].replace(".pgn", ".freq.json")
        path.write_text(json.dumps(out, indent=0), encoding="utf-8")
        print(f"\n{cid}: {games:,} games, {len(positions):,} course positions seen. Common replies it doesn't have:")
        for (k, san), n in other.most_common(15):
            at = C.locate(course, k)
            ln = course["lines"][at["line"]]
            print(f"  {n:6,} of {positions[k]:6,}  {C.move_text(ln['moves'][:at['at']])}  ->  {san}")


if __name__ == "__main__":
    main()
