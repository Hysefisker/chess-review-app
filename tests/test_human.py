"""Maia-2 human view: logic tested with a fake model; one test with the real one if installed."""
import chess
import pytest

from chessreview import human as H
from chessreview.review import make_eval


def fake_review(fen: str, played: str, best: str, cls: str, color="white") -> dict:
    board = chess.Board(fen)
    after = board.copy()
    after.push_uci(played)
    line = lambda uci: {"uci": uci, "san": board.san(chess.Move.from_uci(uci)), "eval": make_eval(cp=0),
                        "text": "", "line": []}
    return {
        "positions": [{"fen": fen, "eval": make_eval(cp=0)}, {"fen": after.fen(), "eval": make_eval(cp=0)}],
        "plies": [{"ply": 1, "color": color, "san": board.san(chess.Move.from_uci(played)), "uci": played,
                   "classification": cls, "best": line(best)}],
        "summary": {},
    }


def fake_predict(table):
    """table: {uci: prob} for ratings < 1700, a different one from 1700 up."""
    calls = []

    def predict(fen, elo_self, elo_oppo):
        calls.append((fen, elo_self, elo_oppo))
        probs = table["high"] if elo_self >= 1700 else table["low"]
        return dict(sorted(probs.items(), key=lambda kv: -kv[1])), 0.6
    predict.calls = calls
    return predict


START = chess.STARTING_FEN


def test_easy_miss_and_natural_mistake():
    r = fake_review(START, "a2a3", "e2e4", "mistake")
    pred = fake_predict({"low": {"e2e4": 0.6, "a2a3": 0.3, "d2d4": 0.1}, "high": {"e2e4": 0.9, "a2a3": 0.1}})
    H.add_human(r, {"white_elo": 1450, "black_elo": 1500}, pred, "blitz")
    h = r["plies"][0]["human"]
    assert h["p_best"] == 0.6 and h["p_played"] == 0.3 and h["played_rank"] == 2
    assert h["tags"] == ["easy-miss", "natural"]
    assert any("easy miss" in n and "e4" in n and "around 1450" in n for n in h["notes"])
    assert [t["san"] for t in h["top"]] == ["e4", "a3", "d4"]
    assert r["positions"][0]["human_win"] == 60.0
    assert r["human"]["summary"]["white"]["easy_miss"] == 1


def test_hard_move_gets_a_rating_ladder():
    r = fake_review(START, "e2e4", "g1f3", "blunder")
    pred = fake_predict({"low": {"e2e4": 0.8, "g1f3": 0.05}, "high": {"g1f3": 0.7, "e2e4": 0.2}})
    H.add_human(r, {"white_elo": 1250, "black_elo": 1300}, pred, "rapid")
    h = r["plies"][0]["human"]
    assert "hard" in h["tags"] and "natural" in h["tags"]
    assert [b["label"] for b in h["ladder"]] == [b[0] for b in H.BINS]
    assert any("1700+ usually find it" in n for n in h["notes"])
    # opponent rating stays fixed while the mover's rating walks the ladder
    assert {c[2] for c in pred.calls if c[0] == START} == {1300}


def test_unusual_blunder_but_not_unusual_inaccuracy():
    pred = fake_predict({"low": {"e2e4": 0.3, "d2d4": 0.69, "a2a3": 0.01}, "high": {"e2e4": 0.6}})
    r = fake_review(START, "a2a3", "e2e4", "blunder")
    H.add_human(r, {"white_elo": 1500, "black_elo": 1500}, pred, "blitz")
    assert "unusual" in r["plies"][0]["human"]["tags"]
    r = fake_review(START, "a2a3", "e2e4", "inaccuracy")
    H.add_human(r, {"white_elo": 1500, "black_elo": 1500}, pred, "blitz")
    assert "unusual" not in r["plies"][0]["human"]["tags"]


def test_good_moves_get_no_ladder_or_notes():
    r = fake_review(START, "e2e4", "e2e4", "best")
    H.add_human(r, {"white_elo": 1500, "black_elo": 1500}, fake_predict({"low": {"e2e4": 0.5}, "high": {}}), "blitz")
    h = r["plies"][0]["human"]
    assert "ladder" not in h and h["notes"] == [] and h["tags"] == []
    assert r["human"]["summary"]["white"]["typical"] == 100.0


def test_missing_rating_is_assumed_and_said_so():
    r = fake_review(START, "a2a3", "e2e4", "mistake")
    H.add_human(r, {}, fake_predict({"low": {"e2e4": 0.6, "a2a3": 0.1}, "high": {"e2e4": 0.9}}), "rapid")
    h = r["plies"][0]["human"]
    assert h["elo"] == H.DEFAULT_ELO and h["assumed"]
    assert "(rating assumed)" in h["notes"][0]


def test_rating_wording_outside_maia_range():
    assert H.players(2600) == "players rated 2000+"
    assert H.players(900) == "players rated under 1100"
    assert H.bin_label(1999) == "1900" and H.bin_label(2000) == "2000+"
    assert H.model_kind("bullet") == "blitz" and H.model_kind("daily") == "rapid" and H.model_kind(None) == "rapid"


@pytest.mark.skipif(not H.available(), reason="Maia-2 not installed")
def test_real_maia_black_to_move():
    """Black-to-move positions are mirrored inside Maia; moves must come back as Black's legal moves."""
    fen = "rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 1 2"
    try:
        out = H.Maia().top_moves("blitz", fen, 1500, 1500)
    except Exception as e:  # weights not downloaded and no network
        pytest.skip(f"Maia-2 model unavailable: {e}")
    board = chess.Board(fen)
    assert all(chess.Move.from_uci(m["uci"]) in board.legal_moves for m in out["top"])
    assert out["top"][0]["san"] == "Nc6"
    assert 0 < out["win"] < 100


def test_equally_good_alternatives_count_as_found():
    """Engine prefers e4 by a hair; d4 is as good. Players who play d4 found a good move."""
    r = fake_review(START, "a2a3", "e2e4", "mistake")
    board = chess.Board(START)
    r["plies"][0]["alternatives"] = [
        {"uci": "d2d4", "san": "d4", "eval": make_eval(cp=-5), "text": "", "line": []},   # ~0.5% worse: good
        {"uci": "g1f3", "san": "Nf3", "eval": make_eval(cp=-150), "text": "", "line": []},  # clearly worse
    ]
    pred = fake_predict({"low": {"d2d4": 0.55, "e2e4": 0.05, "g1f3": 0.3, "a2a3": 0.1}, "high": {"d2d4": 0.6}})
    H.add_human(r, {"white_elo": 1200, "black_elo": 1200}, pred, "blitz")
    h = r["plies"][0]["human"]
    assert [g["san"] for g in h["good"]] == ["e4", "d4"]
    assert h["p_good"] == 0.6 and h["p_best"] == 0.05
    assert h["tags"] == ["easy-miss"]
    assert "find a good move (e4 or d4) 60%" in h["notes"][0]
    assert h["ladder"][0]["p"] == 0.6


def test_inaccuracies_get_a_sentence_but_no_tags():
    r = fake_review(START, "a2a3", "e2e4", "inaccuracy")
    pred = fake_predict({"low": {"e2e4": 0.01, "a2a3": 0.9}, "high": {"e2e4": 0.01}})
    H.add_human(r, {"white_elo": 1200, "black_elo": 1200}, pred, "blitz")
    h = r["plies"][0]["human"]
    assert h["tags"] == [] and "find e4" in h["notes"][0]
