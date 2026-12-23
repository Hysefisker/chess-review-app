"""Review modes: blitz reclassification, practical move, clock facts."""
import chess
import pytest

from chessreview import modes as M
from chessreview.review import make_eval


def line(start, ucis, cp):
    b, items = start.copy(), []
    for u in ucis:
        m = chess.Move.from_uci(u)
        items.append({"uci": u, "san": b.san(m), "fen": ""})
        b.push(m)
    return {"uci": ucis[0], "san": items[0]["san"], "eval": make_eval(cp=cp), "text": "", "line": items}


def review_with(cls, before_cp, after_cp, best_ucis, reply_ucis, alts=(), clock=None, spent=None, human=None,
                fen=chess.STARTING_FEN, played="a2a3"):
    board = chess.Board(fen)
    after = board.copy()
    after.push_uci(played)
    p = {
        "ply": 1, "move_number": 1, "color": "white", "san": board.san(chess.Move.from_uci(played)), "uci": played,
        "classification": cls, "loss": 0.1, "eval_before": make_eval(cp=before_cp), "eval_after": make_eval(cp=after_cp),
        "played_rank": None, "best": line(board, best_ucis, before_cp),
        "alternatives": [line(board, u, cp) for u, cp in alts],
        "reply": line(after, reply_ucis, after_cp), "notes": [], "clock": clock, "time_spent": spent,
    }
    if human:
        p["human"] = human
    return {
        "positions": [{"fen": board.fen(), "eval": make_eval(cp=before_cp)}, {"fen": after.fen(), "eval": make_eval(cp=after_cp)}],
        "plies": [p],
        "summary": {c: {"accuracy": 80.0, "counts": {}} for c in ("white", "black")},
    }


QUIET_BEST = ["g1f3", "g8f6", "b1c3", "b8c6"]
QUIET_REPLY = ["e7e5", "g1f3", "b8c6", "f1c4"]


def test_long_term_mistake_is_softened_in_blitz_only():
    r = M.derive(review_with("mistake", 30, -120, QUIET_BEST, QUIET_REPLY), {}, "blitz")
    p = r["plies"][0]
    assert p["classification"] == "inaccuracy" and p["engine_classification"] == "mistake"
    assert p["horizon"] == "positional" and "long-term" in p["mode_tags"]
    assert r["summary"]["white"]["counts"]["inaccuracy"] == 1
    r = M.derive(review_with("mistake", 30, -120, QUIET_BEST, QUIET_REPLY), {}, "standard")
    assert r["plies"][0]["classification"] == "mistake" and r["plies"][0]["mode_tags"] == []


def test_blunders_are_never_softened():
    r = M.derive(review_with("blunder", 30, -250, QUIET_BEST, QUIET_REPLY), {}, "blitz")
    assert r["plies"][0]["classification"] == "blunder"


def test_material_loss_keeps_the_grade():
    # 1.h3?? lets ...e5 & ...Qg5 roam; simplest: reply line that captures a pawn for free (e5, d4?? exd4)
    fen = "4k3/8/8/4p3/8/8/3P4/4K3 w - - 0 1"
    r = M.derive(review_with("mistake", 0, -150, ["e1e2", "e8e7"], ["e5d4", "e1e2"], fen=fen, played="d2d4"), {}, "blitz")
    p = r["plies"][0]
    assert p["horizon"] in ("material", "tactic") and p["classification"] == "mistake"


def test_large_eval_drop_is_not_long_term():
    r = M.derive(review_with("mistake", 100, -250, QUIET_BEST, QUIET_REPLY), {}, "blitz")
    assert r["plies"][0]["horizon"] == "large" and r["plies"][0]["classification"] == "mistake"


def test_practical_move():
    human = {"elo": 1200, "assumed": False, "p_played": 0.05, "p_best": 0.05, "good": [], "p_good": 0.4,
             "played_rank": 5, "top": [], "engine_p": {"g1f3": 0.05, "e2e4": 0.40}}
    r = M.derive(review_with("blunder", 30, -250, QUIET_BEST, QUIET_REPLY,
                             alts=[(["e2e4", "e7e5"], 25)], human=human), {}, "blitz")
    p = r["plies"][0]
    assert p["practical"]["san"] == "e4"
    assert any("Practical choice: e4 (+0.25) is nearly as good as Stockfish's Nf3 (+0.30)" in n for n in p["mode_notes"])
    # not shown when the alternative is clearly worse
    r = M.derive(review_with("blunder", 30, -250, QUIET_BEST, QUIET_REPLY,
                             alts=[(["e2e4", "e7e5"], -60)], human=human), {}, "blitz")
    assert "practical" not in r["plies"][0]


@pytest.mark.parametrize("clock,spent,tag", [(8.4, 2.0, "low-clock"), (90.0, 0.1, "premove"), (90.0, 3.0, None)])
def test_clock_facts(clock, spent, tag):
    r = M.derive(review_with("blunder", 30, -250, QUIET_BEST, QUIET_REPLY, clock=clock, spent=spent), {}, "blitz")
    tags = r["plies"][0]["mode_tags"]
    assert (tag in tags) if tag else tags == []


def test_default_mode():
    assert M.default_mode("blitz") == "blitz" and M.default_mode("bullet") == "blitz"
    assert M.default_mode("rapid") == "standard" and M.default_mode(None) == "standard"
    with pytest.raises(ValueError):
        M.derive(review_with("good", 0, 0, QUIET_BEST, QUIET_REPLY), {}, "classical")
