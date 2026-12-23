"""End-to-end tests that run the real engine (skipped if Stockfish isn't installed)."""
import time
from pathlib import Path

import pytest

from chessreview.db import DB
from chessreview.engine import find_stockfish, open_engine
from chessreview.pgnfile import read_pgn_games
from chessreview.review import analyze_game

try:
    find_stockfish()
except FileNotFoundError:
    pytest.skip("Stockfish not installed", allow_module_level=True)

SAMPLE = (Path(__file__).parent / "data" / "sample.pgn").read_text()
TRAP = read_pgn_games(SAMPLE, "me_test")[0]


@pytest.fixture(scope="module")
def trap_review():
    with open_engine() as engine:
        return analyze_game(TRAP["pgn"], engine, depth=12)


def ply(review, label):
    return next(p for p in review["plies"] if f"{p['move_number']}{'.' if p['color'] == 'white' else '...'}{p['san']}" == label)


def test_shape(trap_review):
    assert len(trap_review["plies"]) == 14
    assert len(trap_review["positions"]) == 15
    assert trap_review["positions"][-1]["eval"]["text"] == "#"  # final position is checkmate
    assert trap_review["positions"][-1]["eval"]["win"] == 0.0   # ...and Black won


def test_nxf7_is_a_blunder_with_refutation(trap_review):
    p = ply(trap_review, "5.Nxf7")
    assert p["classification"] == "blunder"
    assert p["reply"]["san"] == "Qxg2"
    assert p["best"]["san"] != "Nxf7"
    assert p["reply"]["line"][0]["fen"]  # each line move carries a FEN for the viewer


def test_allowing_mate_in_one_is_flagged(trap_review):
    p = ply(trap_review, "7.Be2")
    assert p["reply"]["san"] == "Nf3#"
    assert any("mate in 1" in n for n in p["notes"])


def test_clock_and_time_spent(trap_review):
    p = ply(trap_review, "3...Nd4")  # 3:02.2 -> 2:58.0 with +2 increment = 6.2s
    assert p["clock"] == pytest.approx(178.0)
    assert p["time_spent"] == pytest.approx(6.2)


def test_summary_counts(trap_review):
    white = trap_review["summary"]["white"]
    assert white["counts"]["blunder"] >= 1
    assert 0 < white["accuracy"] < trap_review["summary"]["black"]["accuracy"]


def test_web_flow(tmp_path):
    from chessreview.web import create_app

    db = DB(str(tmp_path / "w.db"))
    db.upsert_games([TRAP])
    app = create_app(db, default_depth=10, threads=1)
    c = app.test_client()
    assert c.get("/").status_code == 200
    assert c.get(f"/game/{TRAP['id']}").status_code == 200
    assert c.get(f"/api/game/{TRAP['id']}").get_json()["review"] is None

    c.post(f"/api/game/{TRAP['id']}/analyze", json={"depth": 10})
    for _ in range(120):
        st = c.get(f"/api/game/{TRAP['id']}/status").get_json()
        if st["state"] in ("done", "error"):
            break
        time.sleep(0.25)
    assert st["state"] == "done", st
    data = c.get(f"/api/game/{TRAP['id']}").get_json()
    assert data["review"]["plies"][8]["classification"] == "blunder"
    assert c.get("/api/games").get_json()[0]["reviewed"] == 1

    svg = c.get("/board.svg?fen=rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR%20b%20KQkq%20-%200%201"
                "&lastmove=e2e4&arrows=d7d5:green&flip=1")
    assert svg.status_code == 200 and svg.mimetype == "image/svg+xml"


def test_nxf7_note_reports_material_not_positional(trap_review):
    # The punishment (...Nf3+ forking king and queen) lands ~8 plies deep;
    # the note must not call this a positional problem.
    notes = " ".join(ply(trap_review, "5.Nxf7")["notes"])
    assert "positional" not in notes
    assert "worse off" in notes or "cash in" in notes
