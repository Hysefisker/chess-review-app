"""Training: puzzles, safety drills, opening drills, Leitner progress, recommendations, the web API."""
import chess
import pytest

from chessreview import lessons
from chessreview import training as T
from chessreview.db import DB
from chessreview.review import make_eval


def line(board, ucis, cp=None, mate=None):
    b, items = board.copy(), []
    for u in ucis:
        m = chess.Move.from_uci(u)
        items.append({"uci": u, "san": b.san(m), "fen": None})
        b.push(m)
    return {"uci": ucis[0], "san": items[0]["san"], "eval": make_eval(cp=cp, mate=mate), "line": items}


# A knight fork: White Nc7+ forks king e8 and rook a8.
FORK_FEN = "r3k3/6pp/8/1N6/8/8/5PPP/4K3 w - - 0 1"  # pawns: after the fork White wins


def fork_review(played="b5c7", motif_side="found", alt_cp=0, cls="best"):
    board = chess.Board(FORK_FEN)
    after = board.copy()
    after.push_uci(played)
    best = line(board, ["b5c7", "e8d7", "c7a8"], cp=600)
    p = {"ply": 1, "move_number": 1, "color": "white", "uci": played, "san": board.san(chess.Move.from_uci(played)),
         "classification": cls, "loss": 0.0 if played == "b5c7" else 0.3, "eval_before": make_eval(cp=600),
         "eval_after": make_eval(cp=600 if played == "b5c7" else alt_cp), "best": best,
         "alternatives": [line(board, ["e1d2"], cp=alt_cp)], "notes": [],
         "motifs": [{"tag": "fork", "side": motif_side, "san": "Nc7+", "ply": 0,
                     "text": ("Found: " if motif_side == "found" else "Missed: ") + "Nc7+ forks the king and the rook on a8."}]}
    review = {"positions": [{"fen": board.fen(), "eval": make_eval(cp=600)}, {"fen": after.fen(), "eval": p["eval_after"]}],
              "plies": [p]}
    game = {"id": "g1", "user_color": "white", "white": "me", "black": "them", "white_elo": 1200, "black_elo": 1200,
            "result": "1-0", "time_class": "blitz", "end_time": 1_700_000_000}
    return game, review


@pytest.fixture
def no_derive(monkeypatch):
    # modes.derive needs a full review; these tests give the motifs directly
    monkeypatch.setattr(T.modes, "derive", lambda review, game, mode: review)


def test_a_clear_fork_becomes_a_puzzle(no_derive):
    game, review = fork_review()
    out = T.extract(game, review)
    (pz,) = out["puzzles"]
    assert pz["themes"] == ["fork"] and pz["solution"] == ["b5c7", "e8d7", "c7a8"][:1]
    assert pz["explain"] == ["Nc7+ forks the king and the rook on a8."] and pz["solved_in_game"]
    assert out["group"] is None  # one ply only


def test_no_puzzle_when_other_moves_are_about_as_good(no_derive):
    game, review = fork_review(alt_cp=500)  # 2nd best barely worse: not a puzzle
    assert T.extract(game, review)["puzzles"] == []


def test_a_missed_fork_is_your_blind_spot_and_the_line_runs_to_the_motif(no_derive):
    game, review = fork_review(played="e1d2", motif_side="missed", cls="blunder")
    review["plies"][0]["motifs"][0]["ply"] = 2  # the fork comes on the solver's 2nd move
    (pz,) = T.extract(game, review)["puzzles"]
    assert pz["solution"] == ["b5c7", "e8d7", "c7a8"] and not pz["solved_in_game"] and pz["mine"]


def test_safety_drill_from_a_move_that_allowed_a_tactic(no_derive):
    game, review = fork_review(played="e1d2", motif_side="missed", cls="mistake")
    review["plies"][0]["motifs"].append({"tag": "hanging", "side": "allowed", "ply": 0, "text": "Kd2 leaves the knight undefended."})
    (s,) = T.extract(game, review)["safety"]
    assert s["kind"] == "safety" and s["themes"] == ["hanging"] and "b5c7" in s["good_first"]


# ---------------------------------------------------------------- checking moves

def test_check_move_follows_the_line_and_accepts_good_alternatives(no_derive):
    game, review = fork_review()
    review["plies"][0]["motifs"][0]["ply"] = 2
    pz = T.extract(game, review)["puzzles"][0]
    r = T.check_move(pz, 0, "b5c7")
    assert r["ok"] and not r["done"] and r["reply"] == {"uci": "e8d7", "san": "Kd7"}
    r = T.check_move(pz, 1, "c7a8")
    assert r["ok"] and r["done"] and not r["alt"]
    assert T.check_move(pz, 0, "e1e2") == {"ok": False, "san": "Ke2", "checked": False}  # no engine: only stored lines
    assert T.check_move(pz, 0, "a1a2")["illegal"]


def test_check_move_asks_stockfish_about_other_moves(no_derive):
    from chessreview.engine import find_stockfish
    try:
        path = find_stockfish()
    except FileNotFoundError:
        pytest.skip("Stockfish not installed")
    game, review = fork_review()
    pz = T.extract(game, review)["puzzles"][0]
    with chess.engine.SimpleEngine.popen_uci(path) as eng:
        r = T.check_move(pz, 0, "e1e2", eng, think=0.2)
    assert not r["ok"] and r["checked"] and r["expected_win"] > r["user_win"]


# ---------------------------------------------------------------- openings

def opening_rec(i, moves, loss_at, result="win", color="white"):
    """A fake game record: you play `moves` (both sides), your move at index `loss_at` costs 10%."""
    b, path, nodes = chess.Board(), [], []
    for k, san in enumerate(moves):
        mine = (k % 2 == 0) == (color == "white")
        if mine:
            nodes.append({"key": " ".join(b.fen().split()[:4]), "fen": b.fen(), "path": list(path), "uci": "",
                          "san": san, "loss": 0.10 if k == loss_at else 0.0, "cls": "mistake" if k == loss_at else "good",
                          "best_uci": "d2d4", "best_san": "d4", "good": ["d2d4"], "good_san": ["d4"],
                          "game_id": f"g{i}", "ply": k + 1, "end_time": i})
        b.push_san(san)
        path.append(san)
    return {"puzzles": [], "safety": [], "opening": nodes, "group": f"1.{moves[0]} {moves[1]}", "color": color,
            "result": result, "end_time": i}


def test_opening_leaks_need_repeats_and_skip_the_first_move():
    recs = [opening_rec(i, ["Nf3", "d5", "e4", "dxe4"], loss_at=2) for i in range(3)]
    recs.append(opening_rec(9, ["Nf3", "d5", "g3", "Nf6"], loss_at=0))  # first move: never a drill
    bank = T.build_bank(recs)
    ops = [it for it in bank["items"].values() if it["kind"] == "opening"]
    assert len(ops) == 1
    (o,) = ops
    assert o["path"] == ["Nf3", "d5"] and o["seen"] == 4 and o["main_san"] == "e4" and o["main_n"] == 3
    assert o["group"] == "1.Nf3 d5" and bank["groups"]["1.Nf3 d5"]["games"] == 4
    assert T.main_lines(recs, "1.Nf3 d5")[:3] == [{"san": "Nf3", "n": 4}, {"san": "d5", "n": 4}, {"san": "e4", "n": 3}]


# ---------------------------------------------------------------- progress and selection

def test_leitner_boxes_and_selection(tmp_path, no_derive):
    db = DB(str(tmp_path / "t.db"))
    now = 1_800_000_000
    assert T.record(db, "a", True, now)["box"] == 1
    r = T.record(db, "a", True, now)
    assert r["box"] == 2 and r["due"] == now + 3 * 86400
    r = T.record(db, "a", False, now)
    assert r["box"] == 0 and r["due"] == now + T.RETRY_SECONDS
    bank = {"items": {k: {"id": k, "kind": "tactic", "themes": ["fork"], "priority": p, "mine": True}
                      for k, p in (("a", 0), ("b", 5), ("c", 1))}}
    prog = T.progress_map(db)
    assert T.select_next(bank, prog, now=now)["id"] == "c"                   # nothing due: best new item
    assert T.select_next(bank, prog, now=now + 3600)["id"] == "a"            # the wrong one is due again
    assert T.select_next(bank, prog, exclude=("a", "c"), now=now)["id"] == "b"
    assert T.counts(bank, prog, "tactic", "fork", now=now + 3600)["due"] == 1


def test_recommendations_put_the_biggest_problem_first():
    agg = {"tactics": {"allowed": [{"tag": "hanging", "me": 91, "opp": 70, "z": 4},
                                   {"tag": "fork", "me": 44, "opp": 33, "z": 2.9},
                                   {"tag": "skewer", "me": 2, "opp": 2, "z": 0}],
                       "missed": [{"tag": "fork", "me": 21, "opp": 25, "z": -1.7}]}}
    bank = {"items": {"x": {"id": "x", "kind": "tactic", "themes": ["fork"], "priority": 0},
                      "y": {"id": "y", "kind": "safety", "themes": ["hanging"], "priority": 0}}, "groups": {}}
    recs = T.recommendations(agg, bank, {})
    assert [r["kind"] for r in recs][:2] == ["safety", "tactic"] and recs[1]["theme"] == "fork"
    assert "allow forks 44 times per 100 games (opponents 33)" in recs[1]["why"]


def test_opening_advice_suggests_the_better_reply():
    agg = {"openings": {"black": [
        {"key": "1.e4 b6", "games": 164, "score": 52.1, "win_after_opening": 40.1, "opening_errors_game": 1.7},
        {"key": "1.e4 g6", "games": 30, "score": 70.0, "win_after_opening": 51.3, "opening_errors_game": 1.9}],
        "white_reply": [{"key": "1.Nf3 d5", "games": 113, "score": 50, "win_after_opening": 50, "opening_errors_game": 2.19}]}}
    adv = T.opening_advice(agg)
    assert adv[0]["kind"] == "switch" and adv[0]["better"] == "1.e4 g6" and "51% vs 40%" in adv[0]["text"]
    assert any(a["kind"] == "drill" and a["group"] == "1.Nf3 d5" for a in adv)


def test_lessons_and_guides():
    assert set(T.THEMES) <= set(lessons.TACTICS) and "safety" in lessons.TACTICS
    for lesson in lessons.TACTICS.values():
        assert lesson["what"] and lesson["spot"] and lesson["use"] and lesson["checklist"]
    assert lessons.opening_guide("1.Nf3 d5", "white")["title"].startswith("1.Nf3")
    assert lessons.opening_guide("1.e4 b6", "black") is lessons.OPENINGS["owen"]
    assert lessons.opening_guide("1.d4 b6", "black") is lessons.OPENINGS["b6-d4"]
    assert lessons.opening_guide("1.e4 g6", "black") is lessons.OPENINGS["modern"]
    assert lessons.opening_guide("1.e4 e5", "black") is None


def test_the_trap_in_the_reti_guide_is_a_legal_line():
    b = chess.Board()
    for san in "Nf3 d5 e4 dxe4 Ng5 Nf6 d3 exd3 Bxd3 h6 Nxf7 Kxf7 Bg6+ Kxg6 Qxd8".split():
        b.push_san(san)
    assert not b.pieces(chess.QUEEN, chess.BLACK)


# ---------------------------------------------------------------- web API on an empty database

def test_train_api_on_an_empty_database(tmp_path):
    from chessreview.web import create_app
    app = create_app(DB(str(tmp_path / "t.db")))
    c = app.test_client()
    assert c.get("/practice").status_code == 200
    ov = c.get("/api/train/overview").get_json()
    assert ov["games"] == 0 and ov["recommendations"] == [] and ov["themes"]
    assert c.get("/api/train/next?kind=tactic").get_json() == {"item": None}
    assert c.get("/api/train/lesson/fork").get_json()["title"] == "Forks"
    assert c.get("/api/train/item/nope").status_code == 404
