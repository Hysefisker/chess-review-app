"""Review modes: the same stored analysis, judged for the time control you play.

Modes are applied when a review is shown, not when it is computed, so switching
mode (or improving a rule) never needs Stockfish to run again.

standard  Stockfish's verdicts as they are.
blitz     For 3-5 minute games. Same engine, same thresholds, but
          - a mistake or inaccuracy whose damage is only long-term counts one level
            less (mistake -> inaccuracy -> good). Long-term = no mate, no material
            changing hands in the next 5 moves of the engine lines, no tactic found
            in them, no attack on the king building up, and an eval drop under 3
            pawns. Blunders are never softened;
          - when a move nearly as good as Stockfish's best (within 3 % expected
            points) is far more natural at your rating (Maia-2), it is shown as the
            practical move;
          - mistakes get clock facts: played on a low clock, or instantly (premove).
In both modes a move that one of your opening courses teaches is a "course" move, not a mistake.
Both modes add the tactical motifs from tactics.py and the positional facts from positional.py.
"""
from __future__ import annotations

from collections import Counter
from typing import Optional

import chess

from . import human, leela, positional, tactics
from .review import BAD, CLASSES, mover_cp, mover_mate, mover_win, settled_material

MODES = {
    "standard": "Stockfish's verdicts as they are",
    "blitz": "Short-term damage counts fully, long-term-only mistakes one level less; practical moves and clock facts",
}
LONG_TERM_PLIES = 10      # material must change hands within this many plies to count as short-term
PRACTICAL_LOSS = 0.03     # a practical move may lose at most this much (expected points) vs the best
PRACTICAL_MIN_P = 0.15    # ...and must be played by at least this share of players at your rating
PRACTICAL_RATIO = 2.0     # ...and be at least this many times more popular than the engine's best
LOW_CLOCK = 15.0          # seconds left
PREMOVE = 0.3             # seconds spent
LONG_TERM_MAX_DROP = 3.0  # pawns: a bigger eval drop is never "only long-term"
DOWNGRADE = {"mistake": "inaccuracy", "inaccuracy": "good"}  # blunders are never softened
GENERIC = "No material is lost in the main line: the problem is positional"  # review.explain's note


def default_mode(time_class: Optional[str]) -> str:
    return "blitz" if time_class in ("bullet", "blitz") else "standard"


def _a(word: str) -> str:
    return f"an {word}" if word[0] in "aeiou" else f"a {word}"


def damage(board: chess.Board, after: chess.Board, p: dict) -> str:
    """How a bad move hurts: "mate", "tactic" (a motif in the lines), "attack" (enemy pieces
    gather around the king), "material" (changes hands within LONG_TERM_PLIES), "large"
    (eval drop of 3+ pawns) or "positional"."""
    color = board.turn
    ma, mb = mover_mate(p["eval_after"], color), mover_mate(p["eval_before"], color)
    if (ma is not None and ma < 0) or (mb is not None and mb > 0):
        return "mate"
    if any(m["side"] in ("allowed", "missed") for m in p.get("motifs", [])):
        return "tactic"
    if any(f["tag"] == "king-attack" for f in p.get("positional", [])):
        return "attack"
    reply = [chess.Move.from_uci(m["uci"]) for m in (p.get("reply") or {}).get("line", [])]
    best = [chess.Move.from_uci(m["uci"]) for m in p["best"]["line"]]
    if not reply:
        return "material"  # nothing to measure: don't soften it
    for horizon in (6, LONG_TERM_PLIES):
        if settled_material(after, reply, color, horizon=horizon) - settled_material(board, best, color, horizon=horizon) <= -1:
            return "material"
    if (mover_cp(p["eval_before"], color) - mover_cp(p["eval_after"], color)) / 100 >= LONG_TERM_MAX_DROP:
        return "large"
    return "positional"


def practical_move(p: dict) -> Optional[dict]:
    """A move nearly as good as the engine's best but far more natural at the mover's rating."""
    h = p.get("human")
    if not h or "engine_p" not in h:
        return None
    color = chess.WHITE if p["color"] == "white" else chess.BLACK
    wb = mover_win(p["best"]["eval"], color)
    cands = [line for line in [p["best"]] + p.get("alternatives", [])
             if line["uci"] != p["uci"] and (wb - mover_win(line["eval"], color)) / 100 <= PRACTICAL_LOSS]
    if not cands:
        return None
    ep = h["engine_p"]
    pick = max(cands, key=lambda line: ep.get(line["uci"], 0.0))
    p_pick, p_best = ep.get(pick["uci"], 0.0), ep.get(p["best"]["uci"], 0.0)
    if pick["uci"] == p["best"]["uci"] or p_pick < PRACTICAL_MIN_P or p_pick < PRACTICAL_RATIO * p_best:
        return None
    return {**pick, "p": p_pick, "p_best": p_best}


def _blitz(board: chess.Board, after: chess.Board, p: dict) -> None:
    cls = p["classification"]
    if cls not in BAD:
        return
    if p["horizon"] == "positional" and cls in DOWNGRADE:
        new = DOWNGRADE[cls]
        p["classification"] = new
        p["mode_tags"].append("long-term")
        p["mode_notes"].append(
            f"Long-term only: no tactic and no material changing hands in the next 5 moves of the "
            f"engine lines, so in blitz this counts as {_a(new)}, not {_a(cls)}.")
    clock, spent = p.get("clock"), p.get("time_spent")
    if clock is not None and clock < LOW_CLOCK:
        p["mode_tags"].append("low-clock")
        p["mode_notes"].append(f"Played with {clock:.1f}s left on the clock.")
    elif spent is not None and spent <= PREMOVE:
        p["mode_tags"].append("premove")
        p["mode_notes"].append(f"Played in {spent}s: probably a premove.")
    practical = practical_move(p)
    if practical:
        p["practical"] = practical
        who = human.players(p["human"]["elo"], p["human"].get("assumed", False))
        same = practical["eval"]["text"] == p["best"]["eval"]["text"]
        p["mode_notes"].append(
            f"Practical choice: {practical['san']} ({practical['eval']['text']}) is {'just' if same else 'nearly'} as good as Stockfish's "
            f"{p['best']['san']} ({p['best']['eval']['text']}), and {who} play it {human.pct(practical['p'])} "
            f"of the time (vs {human.pct(practical['p_best'])} for {p['best']['san']}).")


def _course(p: dict) -> None:
    """A gambit costs something on Stockfish's scale on purpose: a move your course teaches is no mistake."""
    p["course"] = True
    if p["classification"] in BAD:
        p["classification"] = "course"
        p["motifs"], p["positional"] = [], []
        p["notes"] = [f"This is the move your opening course teaches. Stockfish would play {p['best']['san']}: "
                      "a gambit gives something up on purpose."]


def derive(review: dict, meta: dict, mode: str) -> dict:
    """Apply a mode to a stored review, in place. Returns the review."""
    if mode not in MODES:
        raise ValueError(f"Unknown mode {mode!r} (choose from {', '.join(MODES)})")
    from .course import book_plies  # course needs training, which needs this module
    positions, plies = review["positions"], review["plies"]
    book = book_plies([p["uci"] for p in plies], meta.get("user_color"))
    for i, p in enumerate(plies):
        board, after = chess.Board(positions[i]["fen"]), chess.Board(positions[i + 1]["fen"])
        p["engine_classification"] = p["classification"]
        p["mode_notes"], p["mode_tags"] = [], []
        prev_capture_to = None
        if i > 0:
            prev = chess.Move.from_uci(plies[i - 1]["uci"])
            if chess.Board(positions[i - 1]["fen"]).is_capture(prev):
                prev_capture_to = prev.to_square
        p["motifs"] = tactics.ply_motifs(board, after, p, prev_capture_to)
        p["positional"] = positional.ply_facts(board, p) if p["classification"] in BAD else []
        if i in book:
            _course(p)
        if p["classification"] in BAD:
            p["horizon"] = damage(board, after, p)
            if p["horizon"] in ("mate", "tactic", "material"):
                # when material or mate decides it, pawn structure is beside the point
                p["positional"] = [f for f in p["positional"] if f["tag"] == "king-attack"]
        if p["positional"]:  # concrete facts replace the generic "the problem is positional" line
            p["notes"] = ["No material is lost in the main line. What changes instead:" if n.startswith(GENERIC) else n
                          for n in p["notes"]]
        if mode == "blitz":
            _blitz(board, after, p)
        if "human" in p:
            p["human"]["notes"], p["human"]["tags"] = human.human_notes(p["classification"], p["san"], p["human"])
        if "leela" in p:
            color = chess.WHITE if p["color"] == "white" else chess.BLACK
            p["leela"]["notes"], p["leela"]["tags"] = leela.leela_notes(
                p["classification"], p, positions, i, mover_win(p["eval_after"], color))

    for color in ("white", "black"):
        mine = [p for p in plies if p["color"] == color]
        s = review["summary"][color]
        s["counts"] = {c: sum(1 for p in mine if p["classification"] == c) for c in [*CLASSES, "course"]}
        s["insights"] = {
            side: dict(Counter(m["tag"] for p in mine for m in p["motifs"] if m["side"] == side))
            for side in ("allowed", "missed", "found")
        }
        s["insights"].update(dict(Counter(t for p in mine for t in p["mode_tags"])))
        s["insights"]["positional"] = dict(Counter(f["tag"] for p in mine for f in p["positional"] if f["side"] == "allowed"))
        s["insights"]["leela"] = dict(Counter(t for p in mine for t in (p.get("leela") or {}).get("tags", [])))
    if review.get("human"):
        hs = review["human"]["summary"]
        review["human"]["summary"] = human.summarize(
            plies, {c: hs[c]["elo"] for c in hs}, {c: hs[c]["assumed"] for c in hs})
    review["mode"] = mode
    return review
