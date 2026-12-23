"""Step 3: tactical motifs detected on the board, in code.

Forks, pins, skewers, discovered attacks, mate threats (back-rank ones named as
such), sacrifices, trapped pieces, pieces left hanging and free captures. Each motif is looked for only on a line the engine actually plays
(the refutation of the move played, or the best line), and claims of winning
material are checked against the material count further down that line. So a
note never describes a tactic Stockfish doesn't back.

Detection is geometric and deliberately simple (no full exchange evaluation):
it describes what is on the board, the engine line decides whether it works.
"""
from __future__ import annotations

from typing import Optional

import chess

from .review import BAD, material, settled_material

VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 100}
SLIDERS = (chess.BISHOP, chess.ROOK, chess.QUEEN)
MAX_OWN_MOVES = 3   # look at up to this many moves of the line's side, while they stay forcing
MAX_MOTIFS = 3      # per ply


def name(board: chess.Board, sq: int) -> str:
    piece = board.piece_at(sq)
    if piece.piece_type == chess.KING:
        return "the king"
    return f"the {chess.piece_name(piece.piece_type)} on {chess.square_name(sq)}"


def _and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


# --------------------------------------------------------------------------- board facts

def real_attackers(board: chess.Board, color: chess.Color, sq: int) -> list[int]:
    """Attackers that could actually capture (a pinned piece can't leave its pin line)."""
    return [a for a in board.attackers(color, sq)
            if not (board.is_pinned(color, a) and sq not in board.pin(color, a))]


def en_prise(board: chess.Board, sq: int) -> Optional[int]:
    """If the piece on `sq` can be won outright, the square of its cheapest attacker, else None.

    "Won outright" = attacked and undefended, or attacked by something cheaper.
    """
    piece = board.piece_at(sq)
    if piece is None or piece.piece_type == chess.KING:
        return None
    defended = bool(board.attackers(piece.color, sq))
    attackers = [a for a in real_attackers(board, not piece.color, sq)
                 if board.piece_type_at(a) != chess.KING or not defended]
    if not attackers:
        return None
    cheapest = min(attackers, key=lambda a: VALUE[board.piece_type_at(a)])
    if not defended or VALUE[board.piece_type_at(cheapest)] < VALUE[piece.piece_type]:
        return cheapest
    return None


def fork_targets(board: chess.Board, sq: int) -> list[int]:
    """Enemy pieces the piece on `sq` attacks that are worth attacking: the king, anything
    more valuable than the attacker, or an undefended piece. Two or more = a fork."""
    piece = board.piece_at(sq)
    out = []
    for t in board.attacks(sq):
        tp = board.piece_at(t)
        if tp is None or tp.color == piece.color:
            continue
        if (tp.piece_type == chess.KING or VALUE[tp.piece_type] > VALUE[piece.piece_type]
                or (tp.piece_type != chess.PAWN and not board.attackers(tp.color, t))):
            out.append(t)
    return out if len(out) >= 2 else []


def line_through(board: chess.Board, sq: int) -> list[tuple[str, int, int]]:
    """Pins and skewers by the slider on `sq`: (kind, front square, back square)."""
    piece = board.piece_at(sq)
    if piece is None or piece.piece_type not in SLIDERS:
        return []
    out = []
    for t in board.attacks(sq):
        front = board.piece_at(t)
        if front is None or front.color == piece.color:
            continue
        df = (chess.square_file(t) > chess.square_file(sq)) - (chess.square_file(t) < chess.square_file(sq))
        dr = (chess.square_rank(t) > chess.square_rank(sq)) - (chess.square_rank(t) < chess.square_rank(sq))
        f, r = chess.square_file(t) + df, chess.square_rank(t) + dr
        while 0 <= f < 8 and 0 <= r < 8:
            s = chess.square(f, r)
            back = board.piece_at(s)
            if back is not None:
                if back.color != piece.color:
                    fv, bv, av = VALUE[front.piece_type], VALUE[back.piece_type], VALUE[piece.piece_type]
                    if back.piece_type == chess.KING and front.piece_type != chess.PAWN:
                        out.append(("pin", t, s))
                    elif front.piece_type == chess.KING and bv >= 3:
                        out.append(("skewer", t, s))
                    elif front.piece_type != chess.PAWN and bv > fv and bv > av:
                        out.append(("pin", t, s))
                    elif fv > bv >= 3 and fv > av:
                        out.append(("skewer", t, s))
                break
            f, r = f + df, r + dr
    return out


def discovered(before: chess.Board, after: chess.Board, move: chess.Move) -> list[tuple[int, int]]:
    """(slider, target) pairs: attacks on the king or a worthwhile piece that `move` uncovered."""
    if before.is_castling(move):
        return []
    side = before.turn
    out = []
    for pt in SLIDERS:
        for s in after.pieces(pt, side):
            if s == move.to_square:
                continue
            for t in after.attacks(s) & ~before.attacks(s):
                tp = after.piece_at(t)
                if tp is None or tp.color == side:
                    continue
                if tp.piece_type == chess.KING or (VALUE[tp.piece_type] >= 3 and (
                        VALUE[tp.piece_type] > VALUE[pt] or not after.attackers(tp.color, t))):
                    out.append((s, t))
    return out


def mate_in_one(board: chess.Board) -> Optional[chess.Move]:
    """A move that mates right away for the side to move, if any."""
    for m in board.legal_moves:
        if board.gives_check(m):
            board.push(m)
            mate = board.is_checkmate()
            board.pop()
            if mate:
                return m
    return None


def back_rank_mate(board: chess.Board, move: chess.Move) -> bool:
    """Is `move` (a mate) a back-rank mate: a rook or queen on the back rank, the king
    there boxed in by its own pieces?"""
    if board.piece_type_at(move.from_square) not in (chess.ROOK, chess.QUEEN):
        return False
    b = board.copy(stack=False)
    b.push(move)
    loser = b.turn
    king = b.king(loser)
    back = 0 if loser == chess.WHITE else 7
    if king is None or chess.square_rank(king) != back or chess.square_rank(move.to_square) != back:
        return False
    front = back + (1 if loser == chess.WHITE else -1)
    f = chess.square_file(king)
    ahead = [chess.square(x, front) for x in (f - 1, f, f + 1) if 0 <= x < 8]
    return all(b.color_at(sq) == loser for sq in ahead)


def mate_threat(before: chess.Board, after: chess.Board) -> Optional[tuple[str, bool]]:
    """(SAN, is it a back-rank mate) of a mate-in-1 the move just played newly threatens."""
    if after.is_check() or after.is_game_over() or mate_in_one(before.copy(stack=False)):
        return None
    b = after.copy(stack=False)
    b.push(chess.Move.null())
    m = mate_in_one(b)
    return (b.san(m), back_rank_mate(b, m)) if m else None


def is_trapped(board: chess.Board, sq: int) -> bool:
    """The piece on `sq` (its side to move) has no safe square: wherever it goes, it can be won.

    It need not be attacked yet; callers confirm the line actually wins it. A piece that
    can't move only because of a check or a pin is not trapped (that's the check or pin).
    """
    piece = board.piece_at(sq)
    if (piece is None or piece.color != board.turn or piece.piece_type in (chess.PAWN, chess.KING)
            or board.is_check() or board.is_pinned(piece.color, sq)):
        return False
    for m in board.legal_moves:
        if m.from_square != sq:
            continue
        taken = board.piece_at(m.to_square)
        if taken is not None and VALUE[taken.piece_type] >= VALUE[piece.piece_type]:
            return False  # it can at least trade itself off
        board.push(m)
        unsafe = en_prise(board, m.to_square) is not None
        board.pop()
        if not unsafe:
            return False
    return True


def _newly_trapped(before: chess.Board, after: chess.Board) -> list[int]:
    """Opponent pieces (to move in `after`) that are trapped now but weren't before the move."""
    them = after.turn
    cands = [sq for pt in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN) for sq in after.pieces(pt, them)]
    cands = [sq for sq in cands if is_trapped(after, sq)]
    if not cands or before.is_check():
        return cands
    prior = before.copy(stack=False)
    prior.push(chess.Move.null())  # the opponent's view before the move
    return [sq for sq in cands if not (prior.piece_at(sq) == after.piece_at(sq) and is_trapped(prior, sq))]


def sacrifice(before: chess.Board, ucis: list[str], k: int) -> Optional[dict]:
    """Move k of the line gives up at least 2 points of material to the very next reply
    (which captures the piece that just moved), and it isn't simply recaptured."""
    if k + 1 >= len(ucis):
        return None
    side, move = before.turn, chess.Move.from_uci(ucis[k])
    b = before.copy(stack=False)
    b.push(move)
    reply = chess.Move.from_uci(ucis[k + 1])
    if reply not in b.legal_moves or reply.to_square != move.to_square or not b.is_capture(reply):
        return None
    reply_san = b.san(reply)
    b.push(reply)
    lost = material(before, side) - material(b, side)
    if lost < 2:
        return None
    if k + 2 < len(ucis):
        nxt = chess.Move.from_uci(ucis[k + 2])
        if nxt in b.legal_moves:
            b.push(nxt)
            if material(before, side) - material(b, side) <= 1:
                return None  # the material comes straight back: a trade, not a sacrifice
    piece = before.piece_type_at(move.from_square)
    what = ("the exchange" if piece == chess.ROOK and lost == 2
            else f"the {chess.piece_name(piece)}" if piece != chess.PAWN else "a pawn")
    moves = [chess.Move.from_uci(u) for u in ucis[k:]]
    back = settled_material(before, moves, side, horizon=10) - material(before, side) >= 0
    return {"what": what, "reply_san": reply_san, "back": back}


# --------------------------------------------------------------------------- lines

def _wins_on(ucis: list[str], start: int, gain_ok: bool, squares: list[int]) -> Optional[int]:
    """First of `squares` captured by the line's side within its next two moves, if the line
    really gains material (`gain_ok`): a piece that is taken back was traded, not won."""
    if not gain_ok:
        return None
    for k in (start + 2, start + 4):
        if k < len(ucis):
            to = chess.Move.from_uci(ucis[k]).to_square
            if to in squares:
                return to
    return None


def line_motifs(start: chess.Board, ucis: list[str], gain_ok: bool,
                prev_capture_to: Optional[int] = None) -> list[dict]:
    """Motifs for the side to move along an engine line.

    Looks at that side's first move, and its next ones while they stay forcing
    (check or capture). `gain_ok`: the line really wins material, so captures of
    en-prise pieces may be called winning.
    """
    b = start.copy(stack=False)
    out: list[dict] = []
    claimed: set[int] = set()  # squares a fork/skewer already said it wins
    last_capture_to = prev_capture_to  # where the other side's previous move captured
    for k, uci in enumerate(ucis[: 2 * MAX_OWN_MOVES - 1]):
        move = chess.Move.from_uci(uci)
        if move not in b.legal_moves:
            break
        if k % 2:
            last_capture_to = move.to_square if b.is_capture(move) else None
            b.push(move)
            continue
        before = b.copy(stack=False)
        san = b.san(move)
        forcing = b.gives_check(move) or b.is_capture(move)
        captured_sq = move.to_square if b.is_capture(move) and not b.is_en_passant(move) else None
        captured = name(before, captured_sq) if captured_sq is not None else None
        b.push(move)
        if b.is_checkmate():
            break  # the mate is the story: the review's notes already tell it

        sac = sacrifice(before, ucis, k)
        if sac:
            forcing = True  # the opponent is expected to take: keep following the line
            out.append({"tag": "sacrifice", "san": san, "ply": k,
                        "text": f"{san} sacrifices {sac['what']} ({san} {sac['reply_san']})"
                                + (", and the line wins the material back" if sac["back"] else "")})
        recapture = captured_sq is not None and captured_sq == last_capture_to  # an exchange, not a free piece
        if (captured_sq is not None and captured_sq not in claimed and not recapture and gain_ok
                and en_prise(before, captured_sq) is not None):
            free = not before.attackers(not before.turn, captured_sq)
            out.append({"tag": "free-capture", "san": san, "ply": k, "sq": captured_sq,
                        "text": f"{san} wins {captured}{' for free' if free else ''}"})
        targets = sorted(fork_targets(b, move.to_square), key=lambda t: -VALUE[b.piece_type_at(t)])
        if targets:
            text = f"{san} forks {_and([name(b, t) for t in targets])}"
            if out and out[-1]["tag"] == "free-capture" and out[-1]["ply"] == k:  # one move, one note
                out.pop()
                text = f"{san} takes {captured} and forks {_and([name(b, t) for t in targets])}"
            won = _wins_on(ucis, k, gain_ok, targets)
            if won is not None:
                text += f", winning {name(b, won)}"
                claimed.add(won)
            out.append({"tag": "fork", "san": san, "ply": k, "text": text})
        for kind, front, back in line_through(b, move.to_square):
            if kind == "pin":
                text = f"{san} pins {name(b, front)} to {name(b, back)}"
            else:  # a skewer is only worth telling when the piece behind is really won
                if back in claimed or _wins_on(ucis, k, gain_ok, [back]) is None:
                    continue
                text = f"{san} skewers {name(b, front)} and {name(b, back)} behind it, winning it"
                claimed.add(back)
            out.append({"tag": kind, "san": san, "ply": k, "text": text})
        for t in _newly_trapped(before, b):
            if t not in claimed and _wins_on(ucis, k, gain_ok, [t]) is not None:
                out.append({"tag": "trapped", "san": san, "ply": k, "text": f"{san} traps {name(b, t)}, winning it"})
                claimed.add(t)
        for s, t in discovered(before, b, move):
            what = "a discovered check" if b.piece_type_at(t) == chess.KING else f"a discovered attack on {name(b, t)}"
            out.append({"tag": "discovered", "san": san, "ply": k,
                        "text": f"{san} opens {what} from {name(b, s)}"})
        threat = mate_threat(before, b)
        if threat:
            mate_san, back_rank = threat
            out.append({"tag": "back-rank" if back_rank else "mate-threat", "san": san, "ply": k,
                        "text": f"{san} threatens {'a back-rank mate' if back_rank else 'mate'} with {mate_san}"})
        if not forcing:
            break
    return out


def _material_gain(board: chess.Board, ucis: list[str]) -> int:
    """Material the side to move gains over the first few plies of a line (settled)."""
    moves = [chess.Move.from_uci(u) for u in ucis]
    return settled_material(board, moves, board.turn, horizon=6) - material(board, board.turn)


# --------------------------------------------------------------------------- per ply

def ply_motifs(board: chess.Board, after: chess.Board, p: dict,
               prev_capture_to: Optional[int] = None) -> list[dict]:
    """Motifs worth telling about one move.

    - your move was bad: what the refutation does to you, what the best move did
    - your move was the best/only move: the tactic you found
    Each motif has tag, side ("allowed" | "missed" | "found") and text.
    `prev_capture_to`: the square the opponent's previous move captured on, if any.
    """
    cls = p["classification"]
    out: list[dict] = []
    played = chess.Move.from_uci(p["uci"])
    played_capture_to = played.to_square if board.is_capture(played) else None
    if cls in BAD:
        reply = [m["uci"] for m in (p.get("reply") or {}).get("line", [])]
        best = [m["uci"] for m in p["best"]["line"]]
        lost_anyway = {chess.Move.from_uci(u).to_square for u in best[1:6:2]}  # taken in the best line too
        if reply:
            out += _hanging(board, after, p, reply)
            for m in line_motifs(after, reply, _material_gain(after, reply) >= 1, played_capture_to):
                if m["tag"] == "free-capture" and out and out[0]["tag"] == "hanging" and m["ply"] == 0:
                    continue  # already told as "leaves X hanging"
                if m["tag"] == "free-capture" and m["sq"] in lost_anyway:
                    continue  # not this move's fault
                out.append({**m, "side": "allowed", "text": f"Refutation: {m['text']}."})
        if best and not after.is_checkmate():
            for m in line_motifs(board, best, _material_gain(board, best) >= 1, prev_capture_to):
                out.append({**m, "side": "missed", "text": f"Missed: {m['text']}."})
    elif cls in ("great", "best") and p.get("played_rank") == 0:
        line = [m["uci"] for m in p["best"]["line"]]  # starts with the move played
        for m in line_motifs(board, line, _material_gain(board, line) >= 1, prev_capture_to):
            if m["ply"] == 0 and not (m["tag"] == "free-capture" and VALUE[board.piece_type_at(played.to_square)] < 3):
                out.append({**m, "side": "found", "text": f"Found: {m['text']}."})
    seen, unique = set(), []
    for m in out:
        key = (m["side"], m["tag"], m.get("san"))
        if key not in seen:
            seen.add(key)
            unique.append(m)
    return unique[:MAX_MOTIFS]


def _hanging(board: chess.Board, after: chess.Board, p: dict, reply: list[str]) -> list[dict]:
    """The refutation starts by taking a piece the move left (or kept) en prise."""
    first = chess.Move.from_uci(reply[0])
    if not after.is_capture(first) or after.is_en_passant(first):
        return []
    sq = first.to_square
    attacker = en_prise(after, sq)
    mover = board.turn
    best = [m["uci"] for m in p["best"]["line"]]
    if any(chess.Move.from_uci(u).to_square == sq for u in best[1:6:2]):
        return []  # the best line gives this piece up too: losing it isn't this move's fault
    moves = [chess.Move.from_uci(u) for u in reply]
    if attacker is None or material(board, mover) - settled_material(after, moves, mover, horizon=6) < 1:
        return []
    reply_san = after.san(first)
    victim = name(after, sq)
    how = ("undefended" if not after.attackers(after.piece_at(sq).color, sq)
           else f"attacked by {name(after, attacker)}")
    move = chess.Move.from_uci(p["uci"])
    if sq == move.to_square and board.is_capture(move) and not board.is_en_passant(move):
        took = board.piece_type_at(move.to_square)
        if VALUE[took] >= VALUE[after.piece_type_at(sq)]:
            return []  # a fair trade: whatever goes wrong, it isn't this piece hanging
        text = (f"{p['san']} takes {name(board, move.to_square)}, but {victim} is {how} there: "
                f"{reply_san} takes it back.")
    elif sq == move.to_square:
        text = f"{p['san']} puts {victim} where it is {how}: {reply_san} takes it."
    elif board.piece_at(sq) == after.piece_at(sq) and en_prise(board, sq) is not None:
        text = f"{victim[0].upper()}{victim[1:]} was already {how}, and {p['san']} doesn't save it: {reply_san} takes it."
    else:
        text = f"Leaves {victim} {how}: {reply_san} takes it."
    return [{"tag": "hanging", "side": "allowed", "san": reply_san, "ply": 0, "text": text}]
