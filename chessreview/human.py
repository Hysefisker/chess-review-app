"""Step 2: how players at a given rating actually play each position (Maia-2).

Stockfish says what is *best*; Maia-2 predicts what a human of a given rating
*plays*. Combining the two separates "you missed a move almost everyone at your
level finds" from "this was genuinely hard", and shows at what rating the right
move becomes the usual choice.

Maia-2 (McIlroy-Young, Anderson et al., NeurIPS 2024) is optional: install it with
`pip install -e ".[human]"`. Its weights (~280 MB per model) download on first use.

`add_human` is pure apart from the `predict` callable it is given, so it can be
tested with a fake model.
"""
from __future__ import annotations

import importlib.util
import os
import threading
from pathlib import Path
from typing import Callable, Optional

import chess

from .review import BAD, mover_win

# Maia-2 groups ratings into these bins; each pair is (label, a rating inside the bin).
BINS = [("<1100", 1050)] + [(str(lo), lo + 50) for lo in range(1100, 2000, 100)] + [("2000+", 2050)]
DEFAULT_ELO = 1500          # used when a game has no rating for a player
GOOD_LOSS = 0.05            # engine moves losing less than this (expected points) vs the best count as good
EASY = 0.50                 # good moves found at least this often: the mistake is an "easy miss"
HARD = 0.10                 # ...found less often than this: "hard to find"
POPULAR = 0.25              # a mistake played at least this often is a "natural" one
RARE = 0.02                 # ...played less often than this is "unusual"
TOP_N = 5

DEFAULT_ROOT = os.environ.get("CHESS_REVIEW_MODELS",
                              str(Path.home() / ".chess-review" / "maia2_models"))

# fen, rating of the side to move, rating of the opponent -> ({uci: prob} sorted desc, White's win prob)
Predict = Callable[[str, int, int], tuple[dict[str, float], float]]
ProgressFn = Callable[[int, int], None]


def available() -> bool:
    return importlib.util.find_spec("maia2") is not None


def model_kind(time_class: Optional[str]) -> str:
    """Maia-2 ships a blitz and a rapid model; pick the closer one."""
    return "blitz" if time_class in ("bullet", "blitz") else "rapid"


def bin_label(elo: int) -> str:
    if elo < 1100:
        return "<1100"
    if elo >= 2000:
        return "2000+"
    return str(elo // 100 * 100)


def pct(p: float) -> str:
    return "<1%" if p < 0.01 else f"{round(p * 100)}%"


def only(p: float) -> str:
    return "under 1%" if p < 0.01 else f"only {pct(p)}"


def players(elo: int, assumed: bool = False) -> str:
    """Who Maia speaks for: it lumps everyone under 1100 and everyone 2000+ together."""
    who = ("players rated under 1100" if elo < 1100 else "players rated 2000+" if elo >= 2000
           else f"players rated around {elo}")
    return who + (" (rating assumed)" if assumed else "")


class Maia:
    """Loads Maia-2 lazily (once per model kind) and serialises inference."""

    def __init__(self, root: str = DEFAULT_ROOT, device: str = "cpu", threads: Optional[int] = None):
        """threads: PyTorch threads. Set it low while Stockfish runs alongside: PyTorch's threads
        spin while they wait for each other, and on a busy CPU that makes it 100x slower."""
        self.root, self.device, self.threads = root, device, threads
        self._models: dict[str, object] = {}
        self._prepared = None
        self._lock = threading.Lock()

    def _model(self, kind: str):
        if kind not in self._models:
            from maia2 import inference, model
            if self.threads:
                import torch
                torch.set_num_threads(self.threads)
            self._models[kind] = model.from_pretrained(type=kind, device=self.device, save_root=self.root)
            if self._prepared is None:
                self._prepared = inference.prepare()
        return self._models[kind]

    def predict(self, kind: str, fen: str, elo_self: int, elo_oppo: int) -> tuple[dict[str, float], float]:
        from maia2 import inference
        with self._lock:
            return inference.inference_each(self._model(kind), self._prepared, fen, int(elo_self), int(elo_oppo))

    def predictor(self, kind: str) -> Predict:
        return lambda fen, a, b: self.predict(kind, fen, a, b)

    def top_moves(self, kind: str, fen: str, elo_self: int, elo_oppo: int, n: int = 8) -> dict:
        board = chess.Board(fen)
        probs, win = self.predict(kind, fen, elo_self, elo_oppo)
        return {"top": _top(board, probs, n), "win": round(win * 100, 1)}


def _top(board: chess.Board, probs: dict[str, float], n: int) -> list[dict]:
    out = []
    for uci in list(probs)[:n]:
        try:
            san = board.san(chess.Move.from_uci(uci))
        except ValueError:
            continue
        out.append({"uci": uci, "san": san, "p": round(probs[uci], 4)})
    return out


def good_moves(p: dict) -> list[dict]:
    """The engine's candidate moves that are about as good as its best (never the move played).

    Only the engine's top lines are known, so this can miss other good moves: the
    resulting "found a good move" rates are lower bounds.
    """
    color = chess.WHITE if p["color"] == "white" else chess.BLACK
    wb = mover_win(p["best"]["eval"], color)
    out = []
    for line in [p["best"]] + p.get("alternatives", []):
        if line["uci"] != p["uci"] and (wb - mover_win(line["eval"], color)) / 100 < GOOD_LOSS:
            out.append({"uci": line["uci"], "san": line["san"]})
    return out


def _or_list(sans: list[str]) -> str:
    return sans[0] if len(sans) == 1 else f"{', '.join(sans[:-1])} or {sans[-1]}"


def human_notes(cls: str, played_san: str, h: dict) -> tuple[list[str], list[str]]:
    """Plain sentences and short tags from Maia's numbers for one move.

    Tags only for mistakes and blunders: an inaccuracy costs too little for
    "easy"/"hard" to matter, so it gets one neutral sentence.
    """
    notes, tags = [], []
    pg, pp = h["p_good"], h["p_played"]
    who = players(h["elo"], h.get("assumed", False))
    good = [g["san"] for g in h["good"]]
    find = (f"find {good[0]}" if len(good) == 1 else f"find a good move ({_or_list(good)})") if good else ""
    tagged = cls in ("mistake", "blunder")

    if cls in BAD:
        if tagged and pg >= EASY:
            tags.append("easy-miss")
            notes.append(f"An easy miss: {who} {find} {pct(pg)} of the time.")
        elif tagged and pg < HARD:
            tags.append("hard")
            notes.append(f"Hard to find: {who} {find} {only(pg)} of the time.")
        else:
            notes.append(f"{who[0].upper()}{who[1:]} {find} {pct(pg)} of the time.")
        ladder = h.get("ladder")
        if ladder and pg < EASY:
            own = bin_label(h["elo"])
            labels = [b["label"] for b in ladder]
            start = labels.index(own) + 1 if own in labels else 0
            usual = next((b["label"] for b in ladder[start:] if b["p"] >= EASY), None)
            if usual:
                notes.append(f"Players rated {usual.rstrip('+')}+ usually find it.")
            elif ladder[-1]["p"] < EASY and own != "2000+":
                notes.append(f"Even 2000+ players find it only {pct(ladder[-1]['p'])} of the time.")

        if tagged and pp >= POPULAR:
            tags.append("natural")
            if h["played_rank"] == 1:
                notes.append(f"A natural mistake: {played_san} is the most popular move at this level ({pct(pp)}).")
            else:
                notes.append(f"A common mistake: {pct(pp)} of {who} play {played_san} too.")
        elif tagged and pp < RARE:
            tags.append("unusual")
            notes.append(f"An unusual {cls}: {only(pp)} of {who} would play {played_san}.")
    elif cls == "great" and pp < 0.30:
        tags.append("strong-find")
        notes.append(f"Strong find: {who} play {played_san} {only(pp)} of the time.")
    return notes, tags


def add_human(review: dict, meta: dict, predict: Predict, kind: str,
              progress: Optional[ProgressFn] = None, fallback_elo: int = DEFAULT_ELO) -> dict:
    """Add Maia's view to a Stockfish review, in place. Returns the review."""
    raw = {"white": meta.get("white_elo"), "black": meta.get("black_elo")}
    elos = {c: int(raw[c]) if raw[c] else fallback_elo for c in raw}
    positions, plies = review["positions"], review["plies"]
    ladder_plies = sum(1 for p in plies if p["classification"] in BAD or p["classification"] == "great")
    total, done = len(positions) + ladder_plies * len(BINS), 0

    def tick():
        nonlocal done
        done += 1
        if progress:
            progress(done, total)

    for i, pos in enumerate(positions):
        board = chess.Board(pos["fen"])
        if not any(board.legal_moves):
            pos.pop("human_win", None)
            tick()
            continue
        me = "white" if board.turn == chess.WHITE else "black"
        opp = "black" if me == "white" else "white"
        probs, win = predict(pos["fen"], elos[me], elos[opp])
        pos["human_win"] = round(win * 100, 1)
        tick()
        if i >= len(plies):
            continue

        p = plies[i]
        ranked = list(probs)
        good = good_moves(p)
        targets = [g["uci"] for g in good] or [p["best"]["uci"]]  # only-moves: track the move itself
        h = {
            "elo": elos[me],
            "assumed": not raw[me],
            "p_played": round(probs.get(p["uci"], 0.0), 4),
            "p_best": round(probs.get(p["best"]["uci"], 0.0), 4),
            "good": good,
            "p_good": round(sum(probs.get(u, 0.0) for u in targets), 4),
            "played_rank": ranked.index(p["uci"]) + 1 if p["uci"] in probs else None,
            "top": _top(board, probs, TOP_N),
            # Maia's probability for each of the engine's candidate moves (for blitz mode's practical move)
            "engine_p": {line["uci"]: round(probs.get(line["uci"], 0.0), 4)
                         for line in [p["best"]] + p.get("alternatives", [])},
        }
        if p["classification"] in BAD or p["classification"] == "great":
            ladder = []
            for label, rep in BINS:
                at = predict(pos["fen"], rep, elos[opp])[0]
                ladder.append({"label": label, "p": round(sum(at.get(u, 0.0) for u in targets), 4)})
                tick()
            h["ladder"] = ladder
        h["notes"], h["tags"] = human_notes(p["classification"], p["san"], h)
        p["human"] = h

    review["human"] = {"model": f"Maia-2 {kind}", "kind": kind,
                       "summary": summarize(plies, elos, {c: not raw[c] for c in raw})}
    return review


def summarize(plies: list[dict], elos: dict, assumed: dict) -> dict:
    summary = {}
    for color in ("white", "black"):
        mine = [p for p in plies if p["color"] == color and "human" in p and p["classification"] != "forced"]
        tags = [t for p in mine for t in p["human"]["tags"]]
        summary[color] = {
            "elo": elos[color],
            "assumed": assumed[color],
            # How often the move played was the single most likely move at that rating.
            "typical": round(100 * sum(1 for p in mine if p["human"]["played_rank"] == 1) / len(mine), 1) if mine else None,
            **{t.replace("-", "_"): tags.count(t) for t in ("easy-miss", "hard", "natural", "unusual", "strong-find")},
        }
    return summary
