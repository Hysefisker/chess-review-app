"""Positional facts (step 3, part 2): refutation vs best line."""
import chess

from chessreview import positional as P


def ply(fen, played, best_line, reply_line, san=None):
    board = chess.Board(fen)
    after = board.copy()
    after.push_uci(played)
    sans = lambda b, ucis: b.san(chess.Move.from_uci(ucis[0]))
    return board, {
        "uci": played, "san": san or board.san(chess.Move.from_uci(played)),
        "best": {"uci": best_line[0], "san": sans(board, best_line), "line": [{"uci": u} for u in best_line]},
        "reply": {"uci": reply_line[0], "line": [{"uci": u} for u in reply_line]},
    }


def test_king_facts():
    b = chess.Board("r4rk1/5ppp/8/8/8/8/5PPP/R4RK1 w - - 0 1")
    assert P.castled_side(b, chess.WHITE) == "king" and P.pawn_shield(b, chess.WHITE) == 3
    assert P.open_files_at_king(b, chess.WHITE) == set()
    b = chess.Board("6k1/5ppp/8/8/8/8/5P1P/5RK1 w - - 0 1")
    assert P.pawn_shield(b, chess.WHITE) == 2
    # queen next to the king, bishop on c5 aiming at f2
    assert P.king_attackers(chess.Board("6k1/8/8/2b5/8/8/6q1/6K1 w - - 0 1"), chess.WHITE) == 2


def test_pawn_structure():
    b = chess.Board("4k3/8/8/8/8/2P5/P1P5/4K3 w - - 0 1")
    assert P.doubled_files(b, chess.WHITE) == {2}
    assert P.isolated_pawns(b, chess.WHITE) == {chess.A2, chess.C2, chess.C3}  # no b- or d-pawns
    b = chess.Board("4k3/8/8/1P6/8/8/8/4K3 w - - 0 1")
    assert P.passed_pawns(b, chess.WHITE) == {chess.B5}


def test_giving_up_castling():
    fen = "r3k2r/pppq1ppp/8/8/8/8/PPPQ1PPP/R3K2R w KQkq - 0 1"
    board, p = ply(fen, "e1e2", ["e1g1", "e8g8"], ["e8g8"])
    facts = P.ply_facts(board, p)
    assert any(f["tag"] == "king-safety" and "Ke2 gives up the right to castle (O-O castles instead)" in f["text"]
               for f in facts)


def test_pushing_a_shield_pawn():
    fen = "r5k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1"
    board, p = ply(fen, "g2g4", ["h2h3", "a8b8", "a1b1", "b8a8"], ["a8b8", "a1b1", "b8a8"])
    texts = [f["text"] for f in P.ply_facts(board, p)]
    assert any("pawn shield" in t and "2 pawns" in t for t in texts)


def test_development_and_activity():
    b = chess.Board()
    assert sorted(P.undeveloped(b, chess.WHITE)) == [chess.B1, chess.C1, chess.F1, chess.G1]
    assert P.mobility(b, chess.WHITE) == 20 and P.mobility(b, chess.BLACK) is None  # not Black's turn


def test_missed_structure_damage_is_reported_for_the_opponent():
    # Bxc6+ would double Black's c-pawns; instead White plays a quiet move
    fen = "r3k3/ppp5/2n5/1B6/8/8/8/4K3 w - - 0 5"
    board, p = ply(fen, "e1e2", ["b5c6", "b7c6", "e1e2", "e8e7"], ["e8e7", "e2e3", "e7e6", "e3e4", "e6e7"])
    facts = [f for f in P.ply_facts(board, p) if f["side"] == "missed"]
    assert any("Bxc6+ would have left Black with doubled pawns on the c-file" in f["text"] for f in facts), facts
