"""Leela: intuition (policy) vs calculation (search). Mostly with a fake engine."""
from pathlib import Path

import chess
import pytest

from chessreview import leela as L
from chessreview.review import make_eval

# Real lc0 output (shortened): two moves and the root
LINES = [
    "info depth 1 seldepth 1 time 30 nodes 1 score cp 3 nps 33 tbhits 0 pv b8c6",
    "info string g8f6  (159 ) N:       0 (+ 0) (P:  9.43%) (WL:  -.-----) (D: -.---) (M:  -.-) (Q: -0.03481) (U: 0.16462) (S:  0.12981) (V:  -.----) ",
    "info string b8c6  (36  ) N:       0 (+ 0) (P: 69.41%) (WL:  -.-----) (D: -.---) (M:  -.-) (Q: -0.03481) (U: 1.21126) (S:  1.17645) (V:  -.----) ",
    "info string node  (  29) N:       1 (+ 0) (P:  0.00%) (WL: -0.03543) (D: 0.657) (M: 195.9) (Q: -0.03543) (V: -0.0348) ",
    "bestmove b8c6",
]


def test_parse_stats_reads_moves_root_and_best():
    r = L.parse_stats(LINES)
    assert set(r["moves"]) == {"g8f6", "b8c6"}  # the root's "node" line is not a move
    assert r["moves"]["b8c6"]["p"] == pytest.approx(0.6941)
    assert r["root"] == {"n": 1, "wl": -0.03543, "d": 0.657}
    assert r["best"] == "b8c6"


def test_raw_policy_undoes_the_temperature():
    # shown values at T=1.359 for three moves; raw = shown^T renormalised
    raw = L.raw_policy({"a": 0.2073, "b": 0.1752, "c": 0.0926}, 1.359)
    assert list(raw) == ["a", "b", "c"]
    assert sum(raw.values()) == pytest.approx(1.0)
    assert raw["a"] / raw["c"] == pytest.approx((0.2073 / 0.0926) ** 1.359)
    assert L.raw_policy({"a": 0.5, "b": 0.5}, 1.0) == {"a": 0.5, "b": 0.5}


# ---------------------------------------------------------------- add_leela with a fake engine

class FakeEngine:
    """Policy and choices given per FEN; the ladder switches to `late` from `switch_at` nodes."""
    name = "fake-net"

    def __init__(self, policy, ladder_best=None, value=0.6):
        self.policy, self.ladder_best, self.value = policy, ladder_best or {}, value

    def evaluate(self, fen, nodes=1, fresh=True):
        pol = dict(sorted(self.policy.get(fen, {}).items(), key=lambda x: -x[1]))
        return {"policy": pol, "value": self.value, "best": next(iter(pol), None), "n": nodes}

    def ladder(self, fen, budgets=L.LADDER):
        choices = self.ladder_best.get(fen, {})
        out, cur = [], None
        for b in budgets:
            cur = choices.get(b, cur) or next(iter(self.policy.get(fen, {})), None)
            out.append({"nodes": b, "best": cur, "n": b, "value": self.value, "policy": {}})
        return out


def line(board, ucis, cp):
    b, items = board.copy(), []
    for u in ucis:
        m = chess.Move.from_uci(u)
        items.append({"uci": u, "san": b.san(m)})
        b.push(m)
    return {"uci": ucis[0], "san": items[0]["san"], "eval": make_eval(cp=cp), "line": items}


def one_ply_review(cls="blunder", played="a2a3", best="e2e4", maia_good=None, alt_cp=-200):
    board = chess.Board()
    after = board.copy()
    after.push_uci(played)
    p = {"ply": 1, "move_number": 1, "color": "white", "uci": played, "san": board.san(chess.Move.from_uci(played)),
         "classification": cls, "eval_before": make_eval(cp=30), "eval_after": make_eval(cp=-250),
         "best": line(board, [best], 30), "alternatives": [line(board, ["d2d4"], alt_cp)], "notes": []}
    if maia_good is not None:
        p["human"] = {"p_good": maia_good}
    return {"positions": [{"fen": board.fen(), "eval": make_eval(cp=30)}, {"fen": after.fen(), "eval": make_eval(cp=-250)}],
            "plies": [p]}, board.fen()


def test_add_leela_stores_policy_numbers_and_the_ladder():
    review, fen = one_ply_review()
    eng = FakeEngine({fen: {"e2e4": 0.6, "d2d4": 0.3, "a2a3": 0.01}})
    L.add_leela(review, eng)
    lz = review["plies"][0]["leela"]
    assert (lz["p_played"], lz["p_best"], lz["p_good"], lz["played_rank"], lz["instinct"]) == (0.01, 0.6, 0.6, 3, "e2e4")
    assert lz["engine_p"] == {"e2e4": 0.6, "d2d4": 0.3}
    assert lz["found_at"] == 1 and all(s["ok"] for s in lz["ladder"])
    assert review["positions"][0]["leela_win"] == 60.0       # White to move: value as is
    assert review["positions"][1]["leela_win"] == 40.0       # Black to move: flipped to White's view
    assert review["leela"]["network"] == "fake-net"


def test_found_only_after_search():
    review, fen = one_ply_review()
    eng = FakeEngine({fen: {"d2d4": 0.7, "e2e4": 0.05, "a2a3": 0.01}}, {fen: {1: "d2d4", 128: "e2e4"}})
    L.add_leela(review, eng)
    lz = review["plies"][0]["leela"]
    assert lz["found_at"] == 128 and [s["ok"] for s in lz["ladder"]] == [False, False, True, True]


def test_inaccuracies_get_no_ladder():
    review, fen = one_ply_review(cls="inaccuracy")
    L.add_leela(review, FakeEngine({fen: {"e2e4": 0.6, "a2a3": 0.1}}))
    assert "ladder" not in review["plies"][0]["leela"] and "p_played" in review["plies"][0]["leela"]


# ---------------------------------------------------------------- notes: lapse / pattern / calculation / trap

def notes_for(policy, maia_good=None, ladder_best=None, cls="blunder", value=0.8, alt_cp=-200):
    # value is for the side to move; after White's move it is Black: 0.8 = 20% for White = Stockfish's 20%
    review, fen = one_ply_review(cls=cls, maia_good=maia_good, alt_cp=alt_cp)
    L.add_leela(review, FakeEngine({fen: policy}, {fen: ladder_best or {}}, value))
    p = review["plies"][0]
    return L.leela_notes(cls, p, review["positions"], 0, 20.0)


def test_lapse_pattern_and_calculation():
    strong = {"e2e4": 0.6, "a2a3": 0.01}
    assert notes_for(strong, maia_good=0.7)[1] == ["lapse"]
    notes, tags = notes_for(strong, maia_good=0.1)
    assert tags == ["pattern"] and notes[0].startswith("Pattern to learn: a strong player plays e4 at a glance")
    assert "most players at your rating don't find a good move (Maia: 10%)" in notes[0]
    # Leela's instinct is a different good move: it is named, with Stockfish's best alongside
    notes = notes_for({"d2d4": 0.6, "e2e4": 0.3, "a2a3": 0.01}, 0.1, alt_cp=25)[0]  # d4 good too
    assert "plays d4 at a glance, also a good move" in notes[0] and "Stockfish's best is e4" in notes[0]
    # good moves together 40%+, but Leela's first pick isn't one of them
    notes, tags = notes_for({"g1f3": 0.45, "e2e4": 0.3, "d2d4": 0.2, "a2a3": 0.01}, 0.1, {1: "g1f3", 16: "e2e4"}, alt_cp=25)
    assert tags == ["pattern"] and "leans to the good moves (e4 and others get 50%" in notes[0]
    notes, tags = notes_for({"d2d4": 0.7, "e2e4": 0.05, "a2a3": 0.01}, 0.1, {1: "d2d4", 128: "e2e4"})
    assert tags == ["calculation"] and "after 128 nodes" in notes[0]
    assert notes_for({"d2d4": 0.9, "e2e4": 0.05, "a2a3": 0.01}, 0.1, {1: "d2d4"})[1] == ["calculation"]


def test_trap_when_the_move_is_leelas_instinct_or_the_position_looks_fine():
    tags = notes_for({"a2a3": 0.5, "e2e4": 0.45}, 0.1)[1]
    assert "trap" in tags
    # not Leela's choice, but after it the network still thinks White is fine (60%) while Stockfish says 20%
    tags = notes_for({"e2e4": 0.8, "a2a3": 0.01}, 0.1, value=0.4)[1]  # Black to move after a3: 40% -> 60% for White
    assert tags == ["pattern", "trap"]


def test_great_move_found_by_calculation():
    review, fen = one_ply_review(cls="great", played="e2e4", best="e2e4")
    L.add_leela(review, FakeEngine({fen: {"d2d4": 0.9, "e2e4": 0.02}}, {fen: {1: "d2d4", 1024: "e2e4"}}))
    notes, tags = L.leela_notes("great", review["plies"][0])
    assert tags == ["calculated"] and "only 2%" in notes[0]


# ---------------------------------------------------------------- the real engine (small bundled network)

def test_real_lc0_with_the_small_network():
    exe = L.find_lc0()
    small = Path(exe).parent / "791556.pb.gz" if exe else None
    if not exe or not small.exists():
        pytest.skip("lc0 not installed")
    eng = L.Lc0(weights=str(small))
    try:
        r = eng.evaluate(chess.STARTING_FEN, 1)
        assert sum(r["policy"].values()) == pytest.approx(1.0, abs=0.01)
        assert next(iter(r["policy"])) in ("e2e4", "d2d4", "g1f3", "c2c4") and 0.3 < r["value"] < 0.7
        steps = eng.ladder("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3", (1, 16))
        assert [s["nodes"] for s in steps] == [1, 16] and steps[1]["n"] >= 16
    finally:
        eng.close()
