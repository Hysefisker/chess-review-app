"""Turn Stockfish output into a classified, explained game review.

Everything in a review is derived from engine output or from simple board
facts computed in code (material, mate scores). Nothing is guessed.
"""
from __future__ import annotations

import io
import math
from typing import Callable, Optional

import chess
import chess.engine
import chess.pgn

# Display order, best to worst.
CLASSES = ["forced", "great", "best", "excellent", "good", "inaccuracy", "mistake", "blunder"]
BAD = {"inaccuracy", "mistake", "blunder"}

# Thresholds on expected points lost (0..1), same scale Chess.com publishes.
THRESHOLDS = [(0.02, "excellent"), (0.05, "good"), (0.10, "inaccuracy"), (0.20, "mistake")]
# A best move is an "only move" (great) when the 2nd-best loses at least this much.
ONLY_MOVE_GAP = 0.15

PIECE_VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}
MAX_LINE = 12  # plies kept per engine line


# --------------------------------------------------------------------------- evals

def win_pct_from_cp(cp: float) -> float:
    """Lichess' win-probability model: centipawns -> win % for that side."""
    return 50 + 50 * (2 / (1 + math.exp(-0.00368208 * cp)) - 1)


def make_eval(cp: Optional[int] = None, mate: Optional[int] = None,
              winner: Optional[chess.Color] = None) -> dict:
    """An evaluation from White's point of view.

    mate > 0: White mates in N; mate < 0: Black mates in N;
    mate == 0: checkmate is on the board (winner says who won).
    """
    if mate is not None:
        if mate == 0:
            return {"cp": None, "mate": 0, "win": 100.0 if winner == chess.WHITE else 0.0, "text": "#"}
        return {"cp": None, "mate": mate, "win": 100.0 if mate > 0 else 0.0,
                "text": f"M{mate}" if mate > 0 else f"-M{-mate}"}
    cp = int(cp or 0)
    return {"cp": cp, "mate": None, "win": round(win_pct_from_cp(cp), 2), "text": f"{cp / 100:+.2f}"}


def eval_from_score(pov: chess.engine.PovScore) -> dict:
    s = pov.white()
    if s.is_mate():
        m = s.mate()
        if m == 0:  # defensive; engines don't report this for live positions
            return make_eval(mate=0, winner=chess.WHITE if s > chess.engine.Cp(0) else chess.BLACK)
        return make_eval(mate=m)
    return make_eval(cp=s.score())


def terminal_eval(board: chess.Board) -> Optional[dict]:
    """Evaluation of a position with no legal moves, else None."""
    if board.is_checkmate():
        return make_eval(mate=0, winner=not board.turn)
    if board.is_stalemate():
        return make_eval(cp=0)
    return None


def mover_win(ev: dict, color: chess.Color) -> float:
    return ev["win"] if color == chess.WHITE else 100 - ev["win"]


def mover_mate(ev: dict, color: chess.Color) -> Optional[int]:
    """Mate distance from the mover's view: >0 mover mates, <0 mover gets mated."""
    if ev["mate"] in (None, 0):
        return None
    return ev["mate"] if color == chess.WHITE else -ev["mate"]


def move_accuracy(win_before: float, win_after: float) -> float:
    """Lichess' per-move accuracy formula (inputs are win % for the mover)."""
    acc = 103.1668100711649 * math.exp(-0.04354415386753951 * (win_before - win_after)) - 3.166924740191411
    return max(0.0, min(100.0, acc))


def game_accuracy(accs: list[float]) -> Optional[float]:
    """Mean of arithmetic and harmonic mean -- punishes blunders like Lichess does.

    An approximation: not identical to Lichess' or Chess.com's numbers.
    """
    if not accs:
        return None
    arith = sum(accs) / len(accs)
    harm = len(accs) / sum(1 / max(a, 1.0) for a in accs)
    return round((arith + harm) / 2, 1)


def mate_severity(eval_before: dict, eval_after: dict, mover: chess.Color) -> Optional[str]:
    """Lichess-style grading of allowing / missing a forced mate.

    Allowing mate is a blunder unless you were already clearly lost; missing a mate
    matters less the more winning you still are afterwards.
    """
    mb, ma = mover_mate(eval_before, mover), mover_mate(eval_after, mover)
    if ma is not None and ma < 0 and not (mb is not None and mb < 0):
        cp = mover_cp(eval_before, mover)
        return "blunder" if cp > -300 else "mistake" if cp > -700 else "inaccuracy"
    if mb is not None and mb > 0 and not (ma is not None and ma > 0):
        cp = mover_cp(eval_after, mover)
        return "inaccuracy" if cp > 999 else "mistake" if cp > 700 else "blunder"
    return None


def worse(a: str, b: Optional[str]) -> str:
    return b if b and CLASSES.index(b) > CLASSES.index(a) else a


def classify(loss: float, rank: Optional[int], n_legal: int, second_loss: Optional[float]) -> str:
    if n_legal == 1:
        return "forced"
    if rank == 0:
        return "great" if second_loss is not None and second_loss >= ONLY_MOVE_GAP else "best"
    for limit, name in THRESHOLDS:
        if loss < limit:
            return name
    return "blunder"


# --------------------------------------------------------------------------- material

def material(board: chess.Board, color: chess.Color) -> int:
    total = 0
    for piece in board.piece_map().values():
        v = PIECE_VALUES[piece.piece_type]
        total += v if piece.color == color else -v
    return total


def settled_material(board: chess.Board, line: list[chess.Move], color: chess.Color,
                     horizon: int = 6, extend: int = 4) -> int:
    """Material balance (for `color`) at a quiet point near the start of an engine line.

    A point is quiet when the side to move is not in check and the next move is not
    a capture, so we never measure in the middle of an exchange. We look `horizon`
    plies ahead (extended by up to `extend` plies to finish an exchange): the far end
    of an engine line is too speculative to count material on.
    """
    b = board.copy(stack=False)
    settled = None
    limit = min(len(line), horizon + extend)
    for i in range(limit + 1):
        nxt = line[i] if i < len(line) else None
        if not b.is_check() and (nxt is None or not b.is_capture(nxt)):
            settled = material(b, color)
            if i >= horizon:
                break
        if i == limit:
            break
        b.push(nxt)
    return settled if settled is not None else material(b, color)


def mover_cp(ev: dict, color: chess.Color) -> int:
    """Centipawns from the mover's view, with mates mapped to +-10000."""
    if ev["mate"] is not None:
        return 10000 if mover_win(ev, color) >= 50 else -10000
    return ev["cp"] if color == chess.WHITE else -ev["cp"]


def material_phrase(points: int) -> str:
    names = {1: "a pawn", 2: "two pawns (or the exchange)", 3: "a minor piece", 5: "a rook", 9: "the queen"}
    return names.get(points, f"{points} points of material")


# --------------------------------------------------------------------------- lines

def line_items(board: chess.Board, moves: list[chess.Move]) -> list[dict]:
    b = board.copy(stack=False)
    items = []
    for m in moves[:MAX_LINE]:
        san = b.san(m)
        b.push(m)
        items.append({"san": san, "uci": m.uci(), "fen": b.fen()})
    return items


def line_dict(board: chess.Board, moves: list[chess.Move], ev: dict) -> dict:
    moves = moves[:MAX_LINE]
    return {
        "san": board.san(moves[0]),
        "uci": moves[0].uci(),
        "eval": ev,
        "text": board.variation_san(moves),
        "line": line_items(board, moves),
    }


# --------------------------------------------------------------------------- clocks

def parse_time_control(tc: Optional[str]) -> Optional[tuple[float, float]]:
    """'180+2' -> (180, 2); '600' -> (600, 0); daily/unknown -> None."""
    if not tc or "/" in tc or tc in ("-", "?"):
        return None
    try:
        base, _, inc = tc.partition("+")
        return float(base), float(inc or 0)
    except ValueError:
        return None


# --------------------------------------------------------------------------- engine pass

ProgressFn = Callable[[int, int], None]


def analyse_positions(engine: chess.engine.SimpleEngine, boards: list[chess.Board],
                      limit: chess.engine.Limit, multipv: int,
                      progress: Optional[ProgressFn] = None, cache: Optional[dict] = None) -> list[Optional[list]]:
    """`cache` (kept by the caller) remembers the positions of the first moves: the same openings come up in many games."""
    results: list[Optional[list]] = []
    for i, b in enumerate(boards):
        n_legal = b.legal_moves.count()
        at = (b.epd(), limit.depth, multipv) if cache is not None and i < CACHE_PLIES else None
        if n_legal == 0:
            results.append(None)
        elif at in (cache or ()):
            results.append(cache[at])
        else:
            infos = engine.analyse(b, limit, multipv=min(multipv, n_legal))
            results.append([info for info in infos if info.get("pv")])
            if at:
                cache[at] = results[-1]
        if progress:
            progress(i + 1, len(boards))
    return results


def parse_pgn(pgn: str) -> chess.pgn.Game:
    game = chess.pgn.read_game(io.StringIO(pgn))
    if game is None:
        raise ValueError("Could not parse PGN")
    if game.errors:
        raise ValueError(f"PGN has errors: {game.errors[0]}")
    return game


CACHE_PLIES = 24
MAX_SECONDS = 10.0  # per position: a few endgame positions take minutes to reach depth 18


def analyze_game(pgn: str, engine: chess.engine.SimpleEngine, depth: int = 18, multipv: int = 3,
                 progress: Optional[ProgressFn] = None, max_time: Optional[float] = MAX_SECONDS,
                 cache: Optional[dict] = None) -> dict:
    """Analyse every position of a game and build the review dict.

    Each position is searched to `depth`, or for at most `max_time` seconds (None: no cap)."""
    game = parse_pgn(pgn)
    nodes = list(game.mainline())
    boards = [game.board()]
    for node in nodes:
        b = boards[-1].copy(stack=False)
        b.push(node.move)
        boards.append(b)

    analyses = analyse_positions(engine, boards, chess.engine.Limit(depth=depth, time=max_time), multipv, progress, cache)
    review = build_review(game, boards, analyses)
    review["engine"] = engine.id.get("name", "unknown engine")
    review["depth"] = depth
    # positions where the time cap stopped the search before `depth`
    review["capped"] = sum(1 for a in analyses if a and a[0].get("depth", depth) < depth)
    return review


def build_review(game: chess.pgn.Game, boards: list[chess.Board], analyses: list[Optional[list]]) -> dict:
    """Pure function: engine output in, review out (unit-testable without an engine)."""
    nodes = list(game.mainline())
    pos_evals = []
    for b, infos in zip(boards, analyses):
        pos_evals.append(terminal_eval(b) if infos is None else eval_from_score(infos[0]["score"]))

    tc = parse_time_control(game.headers.get("TimeControl"))
    last_clock: dict[chess.Color, Optional[float]] = {chess.WHITE: tc[0] if tc else None,
                                                     chess.BLACK: tc[0] if tc else None}
    plies = []
    for i, node in enumerate(nodes):
        board, after = boards[i], boards[i + 1]
        mover, move = board.turn, node.move
        lines = [(info["pv"], eval_from_score(info["score"])) for info in analyses[i]]
        best_pv, eval_before = lines[0]
        rank = next((k for k, (pv, _) in enumerate(lines) if pv[0] == move), None)
        eval_after = lines[rank][1] if rank is not None else pos_evals[i + 1]

        wb, wa = mover_win(eval_before, mover), mover_win(eval_after, mover)
        loss = max(0.0, wb - wa) / 100
        second_loss = max(0.0, wb - mover_win(lines[1][1], mover)) / 100 if len(lines) > 1 else None
        cls = classify(loss, rank, board.legal_moves.count(), second_loss)
        if cls not in ("forced", "great", "best"):
            cls = worse(cls, mate_severity(eval_before, eval_after, mover))

        # Opponent's best continuation after the move actually played.
        reply_pv = None
        if rank is not None and len(lines[rank][0]) > 1:
            reply_pv = lines[rank][0][1:]
        elif analyses[i + 1]:
            reply_pv = analyses[i + 1][0]["pv"]
        reply = line_dict(after, reply_pv, eval_after) if (reply_pv and rank != 0) else None

        notes = explain(board, after, mover, move, best_pv, reply_pv, eval_before, eval_after,
                        cls, rank, plies[-1] if plies else None)

        clock = node.clock()
        spent = None
        if clock is not None and last_clock[mover] is not None:
            spent = round(max(0.0, last_clock[mover] - clock + (tc[1] if tc else 0)), 1)
        if clock is not None:
            last_clock[mover] = clock

        plies.append({
            "ply": i + 1,
            "move_number": board.fullmove_number,
            "color": "white" if mover == chess.WHITE else "black",
            "san": board.san(move),
            "uci": move.uci(),
            "classification": cls,
            "loss": round(loss, 4),
            "accuracy": round(move_accuracy(wb, wa), 1),
            "eval_before": eval_before,
            "eval_after": eval_after,
            "win_before": round(wb, 1),
            "win_after": round(wa, 1),
            "played_rank": rank,
            "best": line_dict(board, best_pv, eval_before),
            "alternatives": [line_dict(board, pv, ev) for pv, ev in lines[1:]],
            "reply": reply,
            "notes": notes,
            "clock": clock,
            "time_spent": spent,
        })

    summary = {}
    for color in ("white", "black"):
        mine = [p for p in plies if p["color"] == color]
        summary[color] = {
            "accuracy": game_accuracy([p["accuracy"] for p in mine if p["classification"] != "forced"]),
            "counts": {c: sum(1 for p in mine if p["classification"] == c) for c in CLASSES},
        }

    return {
        "positions": [{"fen": b.fen(), "eval": e} for b, e in zip(boards, pos_evals)],
        "plies": plies,
        "summary": summary,
    }


def explain(board, after, mover, move, best_pv, reply_pv, eval_before, eval_after,
            cls, rank, prev_ply) -> list[str]:
    """Plain-language facts about a move, computed from engine lines and the board."""
    notes = []
    if rank == 0:
        if cls == "great":
            notes.append("The only good move here: every alternative the engine considered is clearly worse.")
        return notes

    best_san = board.san(best_pv[0])
    mate_after = mover_mate(eval_after, mover)
    mate_before = mover_mate(eval_before, mover)

    if after.is_checkmate():
        return notes
    if mate_after is not None and mate_after < 0 and not (mate_before is not None and mate_before < 0):
        notes.append(f"Allows a forced mate in {-mate_after}.")
    if mate_before is not None and mate_before > 0 and not (mate_after is not None and mate_after > 0):
        notes.append(f"Missed a forced mate in {mate_before} starting with {best_san}.")

    if prev_ply and prev_ply["classification"] in ("mistake", "blunder") and cls in ("mistake", "blunder"):
        notes.append(f"Missed the chance to punish the opponent's {prev_ply['classification']} "
                     f"({prev_ply['san']}): {best_san} was the way.")

    if cls in BAD and reply_pv:
        cp_drop = (mover_cp(eval_before, mover) - mover_cp(eval_after, mover)) / 100
        mates_involved = abs(cp_drop) >= 50
        # Measure a short and a longer stretch of both lines; keep the largest loss that
        # the engine's own evaluation backs up (the far end of a line is speculative).
        lost = 0
        for horizon in (6, 10):
            diff = (settled_material(after, reply_pv, mover, horizon=horizon)
                    - settled_material(board, best_pv, mover, horizon=horizon))
            if diff <= -1 and (mates_involved or -diff <= cp_drop + 2):
                lost = max(lost, -diff)
        if lost:
            note = f"In the engine's main lines you end up about {material_phrase(lost)} worse off than after {best_san}."
            if not mates_involved and cp_drop - lost >= 2.5:
                note += (f" The evaluation drops by about {cp_drop:.0f} pawns, so material is not the whole "
                         "story: look at king safety and the initiative in the refutation.")
            notes.append(note)
        elif mate_after is None and mate_before is None:
            if cp_drop < 3:
                notes.append("No material is lost in the main line: the problem is positional "
                             "(king safety, piece activity, structure or initiative).")
            else:
                notes.append("The refutation takes several moves to cash in: step through it to see how.")
    return notes
