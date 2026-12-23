import chess
import pytest

from chessreview import review as R


def moves(board, sans):
    b, out = board.copy(), []
    for s in sans.split():
        m = b.parse_san(s)
        out.append(m)
        b.push(m)
    return out


def test_win_pct_symmetric():
    assert R.win_pct_from_cp(0) == pytest.approx(50)
    assert R.win_pct_from_cp(300) == pytest.approx(100 - R.win_pct_from_cp(-300))
    assert R.win_pct_from_cp(1000) > 95


def test_make_eval_texts():
    assert R.make_eval(cp=125)["text"] == "+1.25"
    assert R.make_eval(mate=3)["text"] == "M3"
    assert R.make_eval(mate=-2) == {"cp": None, "mate": -2, "win": 0.0, "text": "-M2"}
    assert R.make_eval(mate=0, winner=chess.BLACK)["win"] == 0.0


@pytest.mark.parametrize("loss,rank,expected", [
    (0.0, 0, "best"), (0.01, 1, "excellent"), (0.03, 1, "good"),
    (0.07, 2, "inaccuracy"), (0.15, None, "mistake"), (0.35, None, "blunder"),
])
def test_classify_thresholds(loss, rank, expected):
    assert R.classify(loss, rank, n_legal=20, second_loss=0.0) == expected


def test_classify_forced_and_only_move():
    assert R.classify(0.5, None, n_legal=1, second_loss=None) == "forced"
    assert R.classify(0.0, 0, n_legal=20, second_loss=0.3) == "great"


def test_mate_severity():
    # Allowing mate from an equal position is a blunder even if win% math says otherwise.
    assert R.mate_severity(R.make_eval(cp=0), R.make_eval(mate=-3), chess.WHITE) == "blunder"
    assert R.mate_severity(R.make_eval(cp=-800), R.make_eval(mate=-3), chess.WHITE) == "inaccuracy"
    # Black's view: White mating means Black is getting mated.
    assert R.mate_severity(R.make_eval(cp=0), R.make_eval(mate=2), chess.BLACK) == "blunder"
    # Missing a mate but staying totally winning is only an inaccuracy.
    assert R.mate_severity(R.make_eval(mate=2), R.make_eval(cp=1500), chess.WHITE) == "inaccuracy"


def test_settled_material_waits_for_exchange_to_finish():
    # 1.e4 d5: after exd5 Qxd5 material is level again; measuring after exd5 alone would say +1.
    b = chess.Board()
    b.push_san("e4"); b.push_san("d5")
    line = moves(b, "exd5 Qxd5 Nc3 Qa5 d4 Nf6")
    assert R.settled_material(b, line, chess.WHITE) == 0


def test_settled_material_detects_hung_queen():
    b = chess.Board("rnb1kbnr/pppp1ppp/8/4p3/4P2q/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3")
    line = moves(b, "Nxh4 Nf6 Nf3 Bc5")
    assert R.settled_material(b, line, chess.WHITE) == 9


def test_parse_time_control():
    assert R.parse_time_control("180+2") == (180.0, 2.0)
    assert R.parse_time_control("600") == (600.0, 0.0)
    assert R.parse_time_control("1/259200") is None
    assert R.parse_time_control(None) is None


def test_game_accuracy_punishes_blunders():
    steady = R.game_accuracy([90, 90, 90, 90])
    one_blunder = R.game_accuracy([100, 100, 100, 5])
    assert steady == 90.0
    assert one_blunder < 70  # arithmetic mean alone would be 76
