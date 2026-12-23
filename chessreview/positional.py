"""Step 3, part 2: positional facts about a move, computed on the board.

When a mistake loses no material, "the problem is positional" says little. This
module compares the position a few moves into Stockfish's refutation with the
position at the same point of its best line, and reports only what differs, for
the side that made the move:

- king safety: castling given up, a thinner pawn shield, a file opening next to
  the king with an enemy rook or queen on it, more enemy pieces bearing down on
  the squares around the king;
- pawn structure: new doubled or isolated pawns, a new passed pawn for the opponent;
- development (moves 5-15): more knights and bishops still on their starting squares;
- activity: clearly fewer moves available to your pieces.

Comparing two engine lines at the same depth keeps the facts about the move
itself, not about what was already true in the position.
"""
from __future__ import annotations

from typing import Optional

import chess

HORIZON = 6               # plies into each line (the move itself counts as the first)
ATTACKERS_MIN = 3         # report a king attack from this many attackers...
ATTACKERS_MORE = 2        # ...when it is at least this many more than in the best line
OPENING_MOVES = 15        # development is only talked about this early
MOBILITY_DROP = 8         # report activity when you have at least this many fewer moves...
MOBILITY_RATIO = 0.75     # ...and at most this share of the moves in the best line


def _play(board: chess.Board, ucis: list[str], plies: int) -> chess.Board:
    b = board.copy(stack=False)
    for u in ucis[:plies]:
        m = chess.Move.from_uci(u)
        if m not in b.legal_moves:
            break
        b.push(m)
    return b


# --------------------------------------------------------------------------- king

def castled_side(board: chess.Board, color: chess.Color) -> Optional[str]:
    """"king"/"queen" if the king sits on that wing of its back two ranks, else None."""
    k = board.king(color)
    if k is None:
        return None
    rank = chess.square_rank(k) if color == chess.WHITE else 7 - chess.square_rank(k)
    f = chess.square_file(k)
    if rank > 1:
        return None
    return "king" if f >= 5 else "queen" if f <= 2 else None


def pawn_shield(board: chess.Board, color: chess.Color) -> Optional[int]:
    """Own pawns on the three files around a castled king, one or two ranks in front."""
    if castled_side(board, color) is None:
        return None
    k = board.king(color)
    f, r = chess.square_file(k), chess.square_rank(k)
    step = 1 if color == chess.WHITE else -1
    squares = [chess.square(x, r + step * d) for x in (f - 1, f, f + 1) for d in (1, 2)
               if 0 <= x < 8 and 0 <= r + step * d < 8]
    return sum(1 for sq in squares if board.piece_type_at(sq) == chess.PAWN and board.color_at(sq) == color)


def king_attackers(board: chess.Board, color: chess.Color) -> int:
    """Enemy pieces (not pawns or the king) attacking the king or a square next to it."""
    k = board.king(color)
    if k is None:
        return 0
    zone = chess.SquareSet(chess.BB_KING_ATTACKS[k]) | chess.SquareSet.from_square(k)
    attackers = set()
    for sq in zone:
        for a in board.attackers(not color, sq):
            if board.piece_type_at(a) not in (chess.PAWN, chess.KING):
                attackers.add(a)
    return len(attackers)


def open_files_at_king(board: chess.Board, color: chess.Color) -> set[int]:
    """Files at or next to the king with no own pawn and an enemy rook or queen on them."""
    k = board.king(color)
    if k is None:
        return set()
    out = set()
    for f in range(max(0, chess.square_file(k) - 1), min(7, chess.square_file(k) + 1) + 1):
        file_sqs = chess.SquareSet(chess.BB_FILES[f])
        own_pawns = board.pieces(chess.PAWN, color) & file_sqs
        heavy = (board.pieces(chess.ROOK, not color) | board.pieces(chess.QUEEN, not color)) & file_sqs
        if not own_pawns and heavy:
            out.add(f)
    return out


# --------------------------------------------------------------------------- pawns

def doubled_files(board: chess.Board, color: chess.Color) -> set[int]:
    pawns = board.pieces(chess.PAWN, color)
    return {f for f in range(8) if len(pawns & chess.SquareSet(chess.BB_FILES[f])) >= 2}


def isolated_pawns(board: chess.Board, color: chess.Color) -> set[int]:
    pawns = board.pieces(chess.PAWN, color)
    files = {chess.square_file(sq) for sq in pawns}
    return {sq for sq in pawns if (chess.square_file(sq) - 1) not in files and (chess.square_file(sq) + 1) not in files}


def relative_rank(sq: int, color: chess.Color) -> int:
    return chess.square_rank(sq) if color == chess.WHITE else 7 - chess.square_rank(sq)


def is_endgame(board: chess.Board) -> bool:
    """No queens, or at most a rook and a minor piece each."""
    if board.pieces(chess.QUEEN, chess.WHITE) or board.pieces(chess.QUEEN, chess.BLACK):
        return False
    return all(sum(len(board.pieces(pt, c)) * v for pt, v in ((chess.KNIGHT, 3), (chess.BISHOP, 3), (chess.ROOK, 5))) <= 8
               for c in (chess.WHITE, chess.BLACK))


def passed_pawns(board: chess.Board, color: chess.Color) -> set[int]:
    enemy = board.pieces(chess.PAWN, not color)
    out = set()
    for sq in board.pieces(chess.PAWN, color):
        f, r = chess.square_file(sq), chess.square_rank(sq)
        ahead = range(r + 1, 8) if color == chess.WHITE else range(0, r)
        if not any(chess.square(x, y) in enemy for x in (f - 1, f, f + 1) if 0 <= x < 8 for y in ahead):
            out.add(sq)
    return out


HOME = {chess.WHITE: {chess.B1: chess.KNIGHT, chess.G1: chess.KNIGHT, chess.C1: chess.BISHOP, chess.F1: chess.BISHOP},
        chess.BLACK: {chess.B8: chess.KNIGHT, chess.G8: chess.KNIGHT, chess.C8: chess.BISHOP, chess.F8: chess.BISHOP}}


def undeveloped(board: chess.Board, color: chess.Color) -> list[int]:
    """Knights and bishops still on their starting squares."""
    return [sq for sq, pt in HOME[color].items() if board.piece_type_at(sq) == pt and board.color_at(sq) == color]


def mobility(board: chess.Board, color: chess.Color) -> Optional[int]:
    """Legal moves for `color` (its turn), not counting king moves."""
    if board.turn != color or board.is_game_over():
        return None
    return sum(1 for m in board.legal_moves if board.piece_type_at(m.from_square) != chess.KING)


def _file(f: int) -> str:
    return "abcdefgh"[f]


# --------------------------------------------------------------------------- per ply

def _changes(worse: chess.Board, better: chess.Board, color: chess.Color) -> list[tuple[str, str, object]]:
    """What is worse for `color` in `worse` than in `better`: (tag, kind, detail)."""
    out: list[tuple[str, str, object]] = []
    sb, sw = pawn_shield(better, color), pawn_shield(worse, color)
    if sb is not None and sw is not None and sw < sb:
        out.append(("king-safety", "shield", (sw, sb)))
    new_open = open_files_at_king(worse, color) - open_files_at_king(better, color)
    if new_open:
        out.append(("king-safety", "open", " and ".join(f"{_file(f)}-file" for f in sorted(new_open))))
    ab, aw = king_attackers(better, color), king_attackers(worse, color)
    if aw >= ATTACKERS_MIN and aw - ab >= ATTACKERS_MORE:
        out.append(("king-attack", "attackers", (aw, ab)))
    new_doubled = doubled_files(worse, color) - doubled_files(better, color)
    if new_doubled:
        out.append(("structure", "doubled", ", ".join(f"{_file(f)}-file" for f in sorted(new_doubled))))
    better_iso = {chess.square_file(sq) for sq in isolated_pawns(better, color)}
    new_iso = sorted(sq for sq in isolated_pawns(worse, color) if chess.square_file(sq) not in better_iso)
    if new_iso:
        out.append(("structure", "isolated", new_iso))
    better_passed = {chess.square_file(sq) for sq in passed_pawns(better, not color)}
    # A passed pawn matters once it's advanced (5th rank on) or in an endgame.
    new_passed = sorted(sq for sq in passed_pawns(worse, not color) if chess.square_file(sq) not in better_passed
                        and (relative_rank(sq, not color) >= 4 or is_endgame(worse)))
    if new_passed:
        out.append(("structure", "passed", new_passed))
    return out


def _sqs(sqs: list[int]) -> str:
    return ", ".join(chess.square_name(sq) for sq in sqs)


def ply_facts(board: chess.Board, p: dict) -> list[dict]:
    """Positional facts about a bad move, from the refutation vs the best line.

    side "allowed": what gets worse for the side that moved; side "missed": what the
    best move would have done to the opponent. Each fact has tag ("king-safety" |
    "king-attack" | "structure"), side and text.
    """
    if not p.get("reply") or not p.get("best"):
        return []
    color = board.turn
    us, them = ("White", "Black") if color == chess.WHITE else ("Black", "White")
    played = chess.Move.from_uci(p["uci"])
    best_line = [m["uci"] for m in p["best"]["line"]]
    ref_line = [p["uci"]] + [m["uci"] for m in p["reply"]["line"]]
    best, ref = _play(board, best_line, HORIZON), _play(board, ref_line, HORIZON)
    best_san, san = p["best"]["san"], p["san"]
    facts: list[dict] = []

    # Castling given up by the move itself (and not by the best move).
    after = board.copy(stack=False)
    after.push(played)
    best_move = chess.Move.from_uci(best_line[0])
    after_best = board.copy(stack=False)
    after_best.push(best_move)
    best_castles = board.is_castling(best_move)
    if (board.has_castling_rights(color) and not board.is_castling(played) and not after.has_castling_rights(color)
            and (best_castles or after_best.has_castling_rights(color))):
        facts.append({"tag": "king-safety", "side": "allowed", "text": f"{san} gives up the right to castle "
                      f"({best_san} {'castles instead' if best_castles else 'keeps it'})."})

    for tag, kind, d in _changes(ref, best, color):
        text = {
            "shield": lambda: f"The pawn shield in front of {us}'s king gets thinner: {d[0]} pawn{'s' if d[0] != 1 else ''} "
                              f"a few moves into the refutation, {d[1]} after {best_san}.",
            "open": lambda: f"The {d} next to {us}'s king opens up, with an enemy rook or queen on it.",
            "attackers": lambda: f"King attack: a few moves into the refutation, {d[0]} enemy pieces aim at {us}'s king "
                                 f"or the squares around it ({d[1]} after {best_san}).",
            "doubled": lambda: f"{san} leads to doubled pawns on the {d} (not after {best_san}).",
            "isolated": lambda: f"{san} leads to {'an isolated pawn' if len(d) == 1 else 'isolated pawns'} on {_sqs(d)} "
                                f"(not after {best_san}).",
            "passed": lambda: f"{them} gets {'a passed pawn' if len(d) == 1 else 'passed pawns'} on {_sqs(d)} "
                              f"(not after {best_san}).",
        }[kind]()
        facts.append({"tag": tag, "side": "allowed", "text": text})

    # Development and activity: only for the side that moved, and only as "allowed".
    if 5 <= board.fullmove_number <= OPENING_MOVES:
        ub, ur = undeveloped(best, color), undeveloped(ref, color)
        if len(ur) > len(ub):
            names = _sqs(sorted(ur))
            facts.append({"tag": "development", "side": "allowed", "text":
                          f"Development: a few moves into the refutation, {len(ur)} of {us}'s minor pieces "
                          f"{'is' if len(ur) == 1 else 'are'} still at home ({names}); {len(ub)} after {best_san}."})
    mb, mr = mobility(best, color), mobility(ref, color)
    if mb is not None and mr is not None and mb - mr >= MOBILITY_DROP and mr <= MOBILITY_RATIO * mb:
        facts.append({"tag": "activity", "side": "allowed", "text":
                      f"{us}'s pieces get less active: {mr} moves available a few moves into the refutation, "
                      f"{mb} after {best_san}."})

    for tag, kind, d in _changes(best, ref, not color):
        text = {
            "shield": lambda: f"{best_san} would have thinned the pawn shield in front of {them}'s king "
                              f"({d[0]} pawn{'s' if d[0] != 1 else ''} instead of {d[1]}).",
            "open": lambda: f"{best_san} would have opened the {d} next to {them}'s king for {us}'s rook or queen.",
            "attackers": lambda: f"{best_san} would have started a king attack: {d[0]} of {us}'s pieces aiming at "
                                 f"{them}'s king ({d[1]} after {san}).",
            "doubled": lambda: f"{best_san} would have left {them} with doubled pawns on the {d}.",
            "isolated": lambda: f"{best_san} would have left {them} with {'an isolated pawn' if len(d) == 1 else 'isolated pawns'} "
                                f"on {_sqs(d)}.",
            "passed": lambda: f"{best_san} would have given {us} {'a passed pawn' if len(d) == 1 else 'passed pawns'} on {_sqs(d)}.",
        }[kind]()
        facts.append({"tag": tag, "side": "missed", "text": f"Missed: {text}"})
    return facts
