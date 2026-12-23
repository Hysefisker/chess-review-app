"""Step 5: intuition vs calculation, with Leela Chess Zero (lc0).

Leela's neural network gives, before any search, a probability for every move: its
*policy*. That is a very strong player's intuition, what they see at a glance.
Searching (calculating) then confirms or overturns it. Stockfish's deep search is
the reference for what is actually good.

Per position we store Leela's raw policy and its value (how good the position
*looks*). For mistakes, blunders and great moves we also search with growing budgets
(LADDER nodes) and record the first budget at which Leela's choice is a good move.
That separates, for a mistake (with Maia-2's view of players at your rating):
  lapse         most players at your rating find a good move (Maia), and so does a strong
                player's instinct: not a knowledge gap, but attention or time
  pattern       a strong player's instinct finds a good move at once (Leela, 1 node), but
                most players at your rating don't: a pattern to learn
  calculation   even the strong instinct misses it; good moves only appear after a search,
                or not at all: it needed calculating
and, on top of one of those:
  trap          your move is also Leela's first instinct, or the position after it still looks
                fine to the network: it looks right, only calculation shows the refutation

lc0 is optional. Install it to ~/.chess-review/lc0 (see README) or point
CHESS_REVIEW_LC0 / CHESS_REVIEW_LC0_WEIGHTS at the binary and the network.
`add_leela` is pure apart from the `engine` object it is given (tests use a fake).
"""
from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Callable, Optional, Protocol

import chess

from .human import EASY, good_moves, pct

ROOT = Path(os.environ.get("CHESS_REVIEW_LC0_DIR", str(Path.home() / ".chess-review" / "lc0")))
LADDER = (1, 16, 128, 1024)   # node budgets: 1 = the network's instinct, no search
INSTINCT = 0.40               # good moves with at least this much raw policy: seen at a glance
TRAP_P = 0.25                 # a mistake with at least this much raw policy (or Leela's top choice) is a trap
LOOKS_FINE = 20.0             # win% points the network's value of the position after your move
                              # overrates it, compared with Stockfish
TOP_N = 5
DEEP = ("mistake", "blunder", "great")  # moves that get the search ladder (inaccuracies cost too little)

ProgressFn = Callable[[int, int], None]


class Engine(Protocol):
    def evaluate(self, fen: str, nodes: int) -> dict: ...


# --------------------------------------------------------------------------- finding lc0

def find_lc0() -> Optional[str]:
    explicit = os.environ.get("CHESS_REVIEW_LC0")
    if explicit:
        return explicit if Path(explicit).exists() else None
    for cand in (ROOT / "bin" / "lc0.exe", ROOT / "bin" / "lc0", ROOT / "lc0.exe", ROOT / "lc0"):
        if cand.exists():
            return str(cand)
    return shutil.which("lc0")


def find_weights() -> Optional[str]:
    explicit = os.environ.get("CHESS_REVIEW_LC0_WEIGHTS")
    if explicit:
        return explicit if Path(explicit).exists() else None
    nets = sorted(glob.glob(str(ROOT / "*.pb.gz")) + glob.glob(str(ROOT / "*.onnx")),
                  key=lambda f: -os.path.getsize(f))  # the biggest network is usually the strongest
    return nets[0] if nets else None


def available() -> bool:
    return bool(find_lc0() and find_weights())


# --------------------------------------------------------------------------- the engine

MOVE_RE = re.compile(r"^info string (\S+)\s+\(\s*\d+\s*\)\s+N:\s+(\d+).*?\(P:\s+([\d.]+)%\).*?\(Q:\s+([-\d.]+)\)")
NODE_RE = re.compile(r"^info string node\s.*?N:\s+(\d+).*?\(WL:\s+([-\d.]+)\)\s+\(D:\s+([\d.]+)\)")


def parse_stats(lines) -> dict:
    """VerboseMoveStats output of one search -> {moves: {uci: {n, p, q}}, root: {n, wl, d}, best}."""
    moves, root, best = {}, {}, None
    for line in lines:
        m = NODE_RE.match(line)  # the root's line first: it would also match MOVE_RE
        if m:
            root = {"n": int(m.group(1)), "wl": float(m.group(2)), "d": float(m.group(3))}
            continue
        m = MOVE_RE.match(line)
        if m:
            moves[m.group(1)] = {"n": int(m.group(2)), "p": float(m.group(3)) / 100, "q": float(m.group(4))}
        elif line.startswith("bestmove"):
            best = line.split()[1]
    return {"moves": moves, "root": root, "best": best}


def raw_policy(shown: dict, temperature: float) -> dict:
    """Undo lc0's PolicyTemperature: shown ∝ p^(1/T), so p ∝ shown^T. Sorted, most likely first."""
    raw = {u: p ** temperature for u, p in shown.items()}
    total = sum(raw.values()) or 1.0
    return dict(sorted(((u, v / total) for u, v in raw.items()), key=lambda x: -x[1]))


class Lc0:
    """A UCI session with VerboseMoveStats: per-move policy, visits and Q after each search.

    lc0 shows the policy softened by PolicyTemperature T > 1 (shown ∝ p^(1/T)); `evaluate`
    undoes that, so "policy" is the network's raw probability.
    """

    def __init__(self, path: Optional[str] = None, weights: Optional[str] = None, backend: Optional[str] = None):
        self.path, self.weights = path or find_lc0(), weights or find_weights()
        if not self.path or not self.weights:
            raise FileNotFoundError("lc0 or its network not found (see README: Leela)")
        self.backend = backend or os.environ.get("CHESS_REVIEW_LC0_BACKEND")
        self._lock = threading.Lock()
        self.proc = None
        self.temperature = 1.0
        self.name = Path(self.weights).name.split(".pb")[0]

    def _start(self):
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        self.proc = subprocess.Popen([self.path], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, bufsize=1,
                                     cwd=str(Path(self.path).parent), creationflags=flags)
        self._send("uci")
        for line in self._until("uciok"):
            m = re.match(r"option name PolicyTemperature type string default ([\d.]+)", line)
            if m:
                self.temperature = float(m.group(1))
        self._send(f"setoption name WeightsFile value {self.weights}")
        if self.backend:
            self._send(f"setoption name Backend value {self.backend}")
        self._send("setoption name VerboseMoveStats value true")
        self._send("setoption name SmartPruningFactor value 0")  # spend the whole node budget
        self._send("isready")
        list(self._until("readyok"))

    def _send(self, cmd: str):
        self.proc.stdin.write(cmd + "\n")
        self.proc.stdin.flush()

    def _until(self, token: str):
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError("lc0 stopped unexpectedly")
            line = line.strip()
            yield line
            if line.startswith(token):
                return

    def _go(self, nodes: int) -> dict:
        self._send(f"go nodes {nodes}")
        return parse_stats(self._until("bestmove"))

    def evaluate(self, fen: str, nodes: int = 1, fresh: bool = True) -> dict:
        """Search `fen` to `nodes` (fresh=False continues the previous search of the same position).

        Returns policy {uci: raw p} sorted desc, value (side to move's expected score, 0-1, from the
        root's WL and D), best (Leela's choice) and n (root visits)."""
        with self._lock:
            if self.proc is None or self.proc.poll() is not None:
                self._start()
            if fresh:
                self._send("ucinewgame")
                self._send(f"position fen {fen}")
            r = self._go(nodes)
        policy = raw_policy({u: m["p"] for u, m in r["moves"].items()}, self.temperature)
        root = r["root"]
        value = (1 + root["wl"]) / 2 if root else None
        return {"policy": policy, "value": value, "best": r["best"], "n": root.get("n", nodes),
                "visits": {u: m["n"] for u, m in r["moves"].items()}}

    def ladder(self, fen: str, budgets=LADDER) -> list[dict]:
        """Leela's choice at each node budget, re-using the tree between budgets."""
        out = []
        for k, nodes in enumerate(budgets):
            r = self.evaluate(fen, nodes, fresh=(k == 0))
            out.append({"nodes": nodes, "best": r["best"], "n": r["n"], "value": r["value"], "policy": r["policy"]})
        return out

    def close(self):
        if self.proc and self.proc.poll() is None:
            try:
                self._send("quit")
                self.proc.wait(timeout=5)
            except Exception:
                self.proc.kill()
        self.proc = None


# --------------------------------------------------------------------------- per game

def _top(board: chess.Board, policy: dict, n: int = TOP_N) -> list[dict]:
    out = []
    for uci, p in list(policy.items())[:n]:
        try:
            out.append({"uci": uci, "san": board.san(chess.Move.from_uci(uci)), "p": round(p, 4)})
        except ValueError:
            continue
    return out


def add_leela(review: dict, engine, progress: Optional[ProgressFn] = None, budgets=LADDER) -> dict:
    """Add Leela's view to a review, in place. `engine` needs evaluate() and ladder()."""
    positions, plies = review["positions"], review["plies"]
    deep = [i for i, p in enumerate(plies) if p["classification"] in DEEP]
    total, done = len(positions) + len(deep), 0

    def tick():
        nonlocal done
        done += 1
        if progress:
            progress(done, total)

    policies = {}
    for i, pos in enumerate(positions):
        board = chess.Board(pos["fen"])
        if not any(board.legal_moves):
            pos.pop("leela_win", None)
            tick()
            continue
        r = engine.evaluate(pos["fen"], 1)
        policies[i] = r["policy"]
        if r["value"] is not None:  # stored from White's point of view, in %
            pos["leela_win"] = round(100 * (r["value"] if board.turn == chess.WHITE else 1 - r["value"]), 1)
        tick()

    for i, p in enumerate(plies):
        if i not in policies:
            continue
        board = chess.Board(positions[i]["fen"])
        pol = policies[i]
        good = good_moves(p)
        targets = [g["uci"] for g in good] or [p["best"]["uci"]]
        ranked = list(pol)
        lz = {
            "p_played": round(pol.get(p["uci"], 0.0), 4),
            "p_best": round(pol.get(p["best"]["uci"], 0.0), 4),
            "p_good": round(sum(pol.get(u, 0.0) for u in targets), 4),
            "played_rank": ranked.index(p["uci"]) + 1 if p["uci"] in pol else None,
            "instinct": ranked[0] if ranked else None,
            "top": _top(board, pol),
            "targets": targets,
            # the network's probability for each of Stockfish's candidate moves
            "engine_p": {line["uci"]: round(pol.get(line["uci"], 0.0), 4)
                         for line in [p["best"]] + p.get("alternatives", [])},
        }
        if i in deep:
            steps = engine.ladder(positions[i]["fen"], budgets)
            lz["ladder"] = [{"nodes": s["nodes"], "best": s["best"], "ok": s["best"] in targets} for s in steps]
            lz["found_at"] = next((s["nodes"] for s in steps if s["best"] in targets), None)
            tick()
        p["leela"] = lz
    review["leela"] = {"network": getattr(engine, "name", "lc0"), "budgets": list(budgets)}
    return review


# --------------------------------------------------------------------------- notes (display time)

def _glance(lz: dict, best_san: str, positions: Optional[list], index: Optional[int]) -> str:
    """'a strong player plays X at a glance', naming the move Leela's instinct actually picks."""
    seen = None
    if lz.get("found_at") == 1 and positions is not None and index is not None:
        try:
            seen = chess.Board(positions[index]["fen"]).san(chess.Move.from_uci(lz["ladder"][0]["best"]))
        except (ValueError, KeyError, IndexError, TypeError):
            seen = None
    if seen == best_san:
        return f"a strong player plays {best_san} at a glance (Leela's first instinct, before any search)"
    if seen:
        return (f"a strong player plays {seen} at a glance, also a good move (Leela's first instinct, before any "
                f"search; Stockfish's best is {best_san})")
    return (f"a strong player's instinct leans to the good moves ({best_san} and others get {pct(lz['p_good'])} "
            f"of Leela's network before any search)")


def leela_notes(cls: str, p: dict, positions: Optional[list] = None, index: Optional[int] = None,
                stockfish_win_after: Optional[float] = None) -> tuple[list[str], list[str]]:
    """Sentences and tags from Leela's numbers for one move (mistakes, blunders, great moves)."""
    lz = p.get("leela")
    if not lz or "ladder" not in lz:
        return [], []
    notes, tags = [], []
    best_san = p["best"]["san"]
    found = lz.get("found_at")
    if cls in ("mistake", "blunder"):
        maia = (p.get("human") or {}).get("p_good")
        instinct = found == 1 or lz["p_good"] >= INSTINCT
        glance = _glance(lz, best_san, positions, index) if instinct else ""
        if instinct and maia is not None and maia >= EASY:
            tags.append("lapse")
            notes.append(f"Lapse: not a knowledge gap. Most players at your rating find a good move here (Maia: "
                         f"{pct(maia)}), and {glance}: this one is about attention or time.")
        elif instinct:
            tags.append("pattern")
            notes.append(f"Pattern to learn: {glance}"
                         + (f", but most players at your rating don't find a good move (Maia: {pct(maia)})" if maia is not None else "")
                         + ". Puzzles and studying positions like this build exactly that instinct.")
        elif found is None:
            tags.append("calculation")
            notes.append(f"Calculation: even Leela doesn't find a good move within {LADDER[-1]:,} nodes of search "
                         f"(its network gives {best_san} {pct(lz['p_best'])}). Only deep calculation sees it.")
        else:
            tags.append("calculation")
            notes.append(f"Calculation: Leela's network doesn't see {best_san} at first ({pct(lz['p_best'])}); "
                         f"it finds a good move after {found:,} nodes of search.")
        if lz["played_rank"] == 1 or lz["p_played"] >= TRAP_P:
            tags.append("trap")
            notes.append(f"Natural-looking: {p['san']} is {'also Leela’s first instinct' if lz['played_rank'] == 1 else 'a move Leela’s instinct likes too'} "
                         f"({pct(lz['p_played'])}). It looks right; only calculating the reply shows the problem.")
        elif (positions is not None and index is not None and stockfish_win_after is not None
              and positions[index + 1].get("leela_win") is not None):
            color_white = p["color"] == "white"
            looks = positions[index + 1]["leela_win"] if color_white else 100 - positions[index + 1]["leela_win"]
            if looks - stockfish_win_after >= LOOKS_FINE:
                tags.append("trap")
                notes.append(f"Deceptive: after {p['san']} the position still looks fine at a glance "
                             f"(Leela's network: {looks:.0f}% for you), but calculation says {stockfish_win_after:.0f}%.")
    elif cls == "great":
        if found is None or found >= 128:
            tags.append("calculated")
            notes.append(f"Calculated: Leela's network gives {p['san']} only {pct(lz['p_played'])}; "
                         f"it takes search to find. Well calculated.")
        elif found == 1:
            tags.append("instinct")
    return notes, tags
