"""Tactical motif detection (step 3, part 1) on textbook positions."""
import chess
import pytest

from chessreview import tactics as T
from chessreview.review import make_eval


def texts(fen, ucis, gain_ok=True, prev=None):
    return [m["text"] for m in T.line_motifs(chess.Board(fen), ucis, gain_ok, prev)]


@pytest.mark.parametrize("fen,ucis,expected", [
    ("r3k3/8/8/1N6/8/8/8/4K3 w - - 0 1", ["b5c7", "e8e7", "c7a8"],
     ["Nc7+ forks the king and the rook on a8, winning the rook on a8"]),
    ("4k3/8/2n5/8/8/8/8/4KB2 w - - 0 1", ["f1b5"], ["Bb5 pins the knight on c6 to the king"]),
    ("3qk3/8/5n2/8/8/8/8/2B1K3 w - - 0 1", ["c1g5"], ["Bg5 pins the knight on f6 to the queen on d8"]),
    ("4r3/8/8/4k3/8/8/8/R5K1 w - - 0 1", ["a1e1", "e5d5", "e1e8"],
     ["Re1+ skewers the king and the rook on e8 behind it, winning it"]),
    ("4k3/8/8/8/4N3/8/8/4R1K1 w - - 0 1", ["e4c5"], ["Nc5+ opens a discovered check from the rook on e1"]),
    ("6k1/1p3ppp/8/8/8/8/1R6/6K1 w - - 0 1", ["b2d2"], ["Rd2 threatens a back-rank mate with Rd8#"]),
    ("4k3/8/8/2n5/8/4B3/8/4K3 w - - 0 1", ["e3c5"], ["Bxc5 wins the knight on c5 for free"]),
    ("4k3/8/8/2b5/8/8/8/4KB2 w - - 0 1", ["f1c4"], []),           # quiet move: nothing to say
    ("4k3/8/2p5/8/8/8/8/4KB2 w - - 0 1", ["f1b5"], []),           # pawn pins are left out
])
def test_motifs(fen, ucis, expected):
    assert texts(fen, ucis) == expected


def test_threat_that_already_existed_is_not_new():
    # Rb8# is already possible; moving the king doesn't "threaten" it
    assert texts("6k1/5ppp/8/8/8/8/1R6/6K1 w - - 0 1", ["g1f1"]) == []


def test_recapture_is_not_free_material():
    # Black just took on c5 (prev capture square), Bxc5 only takes back
    assert texts("4k3/8/8/2n5/8/4B3/8/4K3 w - - 0 1", ["e3c5"], prev=chess.C5) == []


def test_no_winning_claim_without_material_gain():
    assert texts("4k3/8/8/2n5/8/4B3/8/4K3 w - - 0 1", ["e3c5"], gain_ok=False) == []


def test_en_prise():
    b = chess.Board("4k3/8/8/2n5/8/4B3/8/4K3 w - - 0 1")
    assert b.piece_type_at(T.en_prise(b, chess.C5)) == chess.BISHOP          # undefended
    b = chess.Board("4k3/8/1p6/2n5/8/4B3/8/4K3 w - - 0 1")
    assert T.en_prise(b, chess.C5) is None                                  # defended by a pawn, B for N
    b = chess.Board("4k3/8/1p6/2q5/8/4B3/8/4K3 w - - 0 1")
    assert T.en_prise(b, chess.C5) == chess.E3                              # queen attacked by a bishop


def ply(fen, played, best_line, reply_line, cls="blunder"):
    board = chess.Board(fen)
    after = board.copy()
    after.push_uci(played)

    def line(start, ucis):
        b, items = start.copy(), []
        for u in ucis:
            m = chess.Move.from_uci(u)
            items.append({"uci": u, "san": b.san(m)})
            b.push(m)
        return {"uci": ucis[0], "san": items[0]["san"], "eval": make_eval(cp=0), "line": items}
    return board, after, {
        "uci": played, "san": board.san(chess.Move.from_uci(played)), "classification": cls, "played_rank": None,
        "best": line(board, best_line), "reply": line(after, reply_line) if reply_line else None,
    }


def test_hanging_piece_after_the_move():
    # White moves the bishop to c4 where the d5 pawn takes it
    board, after, p = ply("4k3/8/8/3p4/8/8/8/2B1K3 w - - 0 1", "c1f4", ["c1e3"], ["d5d4"])
    assert T.ply_motifs(board, after, p) == []  # nothing hangs
    board, after, p = ply("4k3/8/8/3p4/8/8/4B3/4K3 w - - 0 1", "e2c4", ["e2d3"], ["d5c4"])
    m = T.ply_motifs(board, after, p)
    assert m[0]["tag"] == "hanging" and m[0]["side"] == "allowed"
    assert m[0]["text"] == "Bc4 puts the bishop on c4 where it is undefended: dxc4 takes it."


def test_fair_trade_is_not_hanging():
    # Bxc5 (takes a knight) bxc5: bishop for knight, not a hanging piece
    board, after, p = ply("4k3/8/1p6/2n5/8/4B3/8/4K3 w - - 0 1", "e3c5", ["e1d2"], ["b6c5"])
    assert [m["tag"] for m in T.ply_motifs(board, after, p)] == []


def test_defended_piece_attacked_by_cheaper_one():
    # Bc4 is defended by the queen on f1, but a pawn attacks it: B for P after dxc4 Qxc4
    board, after, p = ply("4k3/8/8/3p4/8/8/4B3/4KQ2 w - - 0 1", "e2c4", ["e2d3"], ["d5c4", "f1c4"])
    m = T.ply_motifs(board, after, p)
    assert m and m[0]["text"] == "Bc4 puts the bishop on c4 where it is attacked by the pawn on d5: dxc4 takes it."


def test_capture_and_fork_are_one_note():
    # Nxc7+ takes a pawn and forks king and rook
    assert texts("r3k3/2p5/8/1N6/8/8/8/4K3 w - - 0 1", ["b5c7", "e8d8", "c7a8"]) == [
        "Nxc7+ takes the pawn on c7 and forks the king and the rook on a8, winning the rook on a8"]


def test_already_hanging_unless_the_best_line_loses_it_too():
    # The knight on c4 is attacked by the d5 pawn; White plays h3 and dxc4 takes it.
    fen = "4k3/8/8/3p4/2N5/8/7P/4K3 w - - 0 1"
    board, after, p = ply(fen, "h2h3", ["c4e3", "e8d7"], ["d5c4"])   # best line saves the knight
    assert [m["text"] for m in T._hanging(board, after, p, ["d5c4"])] == [
        "The knight on c4 was already undefended, and h3 doesn't save it: dxc4 takes it."]
    board, after, p = ply(fen, "h2h3", ["e1d2", "d5c4"], ["d5c4"])   # best line loses it too
    assert T._hanging(board, after, p, ["d5c4"]) == []


@pytest.mark.parametrize("fen,ucis,expected", [
    # Greek gift: the bishop is given for a pawn, the follow-up threatens mate
    ("r1bq1rk1/pppn1ppp/4p3/3pP3/1b1P4/2NB1N2/PP3PPP/R2QK2R w KQ - 0 9", ["d3h7", "g8h7", "f3g5", "h7g8", "d1h5"],
     ["Bxh7+ sacrifices the bishop (Bxh7+ Kxh7)", "Qh5 threatens mate with Qh7#"]),
    # Exchange sacrifice to open the king, followed by a check
    ("6k1/5pp1/5n1p/8/8/5R2/5PPP/3Q2K1 w - - 0 1", ["f3f6", "g7f6", "d1g4", "g8f8"],
     ["Rxf6 sacrifices the exchange (Rxf6 gxf6)"]),
    # ...b6 cuts off the a7 bishop's retreat; the rook collects it
    ("2r1k3/Bpp5/8/8/8/8/8/4K3 b - - 0 1", ["b7b6", "e1d2", "c8a8", "d2e3", "a8a7"],
     ["b6 traps the bishop on a7, winning it"]),
    ("6k1/1p3ppp/8/8/8/8/1R6/6K1 w - - 0 1", ["b2d2"], ["Rd2 threatens a back-rank mate with Rd8#"]),
])
def test_more_motifs(fen, ucis, expected):
    assert texts(fen, ucis) == expected


def test_a_trade_is_not_a_sacrifice():
    # Bxc6 bxc6: bishop for knight
    assert T.sacrifice(chess.Board("4k3/1p6/2n5/8/8/8/8/4KB2 w - - 0 1"), ["f1b5", "c6d4"], 0) is None
    assert T.sacrifice(chess.Board("4k3/1p6/2n5/1B6/8/8/8/4K3 w - - 0 1"), ["b5c6", "b7c6"], 0) is None


def test_bishop_that_can_escape_is_not_trapped():
    b = chess.Board("rn1qkbnr/ppp1pppp/8/3p3b/6P1/5N1P/PPPPPP2/RNBQKB1R b KQkq - 0 4")
    assert not T.is_trapped(b, chess.H5)  # ...Bg6 is safe


def test_material_coming_straight_back_is_a_trade():
    # Rxf6 gxf6 Rxc8+: the rook on c8 was free anyway, so nothing was sacrificed
    assert T.sacrifice(chess.Board("2r3k1/5pp1/5n1p/8/8/5R2/5PPP/2R3K1 w - - 0 1"), ["f3f6", "g7f6", "c1c8"], 0) is None


def test_skewer_that_wins_nothing_is_not_reported():
    # Re1+ skewers king and rook, but the rook on e8 is defended by the other rook: Kd5 Rxe8 Rxe8
    fen, line = "r3r3/8/8/4k3/8/8/8/R5K1 w - - 0 1", ["a1e1", "e5d5", "e1e8", "a8e8"]
    assert texts(fen, line, gain_ok=T._material_gain(chess.Board(fen), line) >= 1) == []


def test_mating_move_gets_no_other_motif():
    # Rxd8# takes a rook and mates: the mate is told elsewhere, not "wins the rook"
    assert texts("3r2k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1", ["d1d8"]) == []
