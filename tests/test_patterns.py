"""Cross-game patterns (step 4)."""
from pathlib import Path

import pytest

from chessreview import patterns as P


def test_opening_names_from_chesscom_urls():
    def name(slug):
        return P._opening(f'[ECOUrl "https://www.chess.com/openings/{slug}"]\n\n1. e4 *')
    assert name("Owens-Defense...3.Nc3-e6") == {"eco": "", "name": "Owens Defense", "family": "Owens Defense"}
    assert name("Sicilian-Defense-Bowdler-Attack-2.Bc4")["family"] == "Sicilian Defense"
    assert name("Kings-Indian-Attack-Double-Fianchetto")["family"] == "Kings Indian Attack"
    assert P._opening("[Event \"x\"]\n\n1. e4 *")["name"] == "Unknown"


def test_buckets():
    assert [P._bucket_clock(c, 180) for c in (170, 90, 45, 20, 10)] == [0, 1, 2, 3, 4]
    assert P._bucket_clock(None, 180) is None and P._bucket_clock(50, None) is None
    assert [P._bucket_spent(t) for t in (0.2, 2, 5, 30)] == [0, 1, 2, 3]
    assert P.clock_labels(180) == ["2:00+", "1:00–2:00", "0:30–1:00", "0:15–0:30", "under 0:15"]


def test_z_scores():
    assert P.z_two(10, 100, 10, 100) == 0
    assert P.z_two(30, 100, 10, 100) > 3 > P.z_two(12, 100, 10, 100)
    assert P.z_one(80, 100, 0.5) > 5 and P.z_one(50, 100, 0.5) == 0


# ---------------------------------------------------------------- aggregate on synthetic games

def move(me, phase="middlegame", c="good", n=20, clk=100.0, t=2.0, **kw):
    return {"me": me, "n": n, "ph": phase, "c": c, "cm": c, "acc": 90.0, "loss": 0.0, "clk": clk, "t": t,
            "cb": P._bucket_clock(clk, 180), "tb": P._bucket_spent(t), "w": 50.0,
            "al": kw.get("al", []), "mi": [], "fo": [], "po": [], "h": [], "lt": False}


def game(i, moves, outcome="win", color="white", first=("Nf3", "d5", "g3", "Nf6"), max_win=60, min_win=40):
    return {"id": f"g{i}", "end": 1_700_000_000 + i, "tc": "180", "class": "blitz", "base": 180.0, "color": color,
            "outcome": outcome, "termination": "resign", "elo": 1200, "opp_elo": 1200, "acc": 80, "opp_acc": 80,
            "opening": {"eco": "A04", "name": "Reti Opening", "family": "Reti Opening"}, "first": list(first),
            "win_after_opening": 50.0, "max_win": max_win, "min_win": min_win, "final_win": 60, "thrown": None,
            "end_clock": 30, "end_clock_opp": 30, "moves": moves}


def endgame_trouble(i, my_errors):
    """20 endgame moves each side; I blunder `my_errors` of mine, the opponent 1 of theirs."""
    ms = []
    for k in range(20):
        ms.append(move(True, "endgame", "blunder" if k < my_errors else "good", n=40 + k))
        ms.append(move(False, "endgame", "blunder" if k < 1 else "good", n=40 + k))
    return game(i, ms)


def test_a_clear_difference_becomes_a_finding():
    agg = P.aggregate([endgame_trouble(i, 4) for i in range(20)])  # 20% vs 5% over 400 moves each
    f = [x for x in agg["findings"] if x["area"] == "endgame"]
    assert f and f[0]["kind"] == "weakness"
    assert "In endgames you make 4.0× as many mistakes and blunders as your opponents: 20.0 vs 5.0" in f[0]["text"]
    assert all(x["title"] and "practice" in x for x in agg["findings"])
    assert f[0]["title"] == "Endgames" and f[0]["practice"] == {"kind": "safety"}


def test_equal_rates_and_small_samples_say_nothing():
    assert not [x for x in P.aggregate([endgame_trouble(i, 1) for i in range(20)])["findings"] if x["area"] == "endgame"]
    # a big difference on too few moves (2 games = 40 moves each) is not a finding either
    assert not [x for x in P.aggregate([endgame_trouble(i, 4) for i in range(2)])["findings"] if x["area"] == "endgame"]


def test_openings_need_enough_games_and_a_clear_score_difference():
    good = [game(i, [move(True), move(False)], "win", "black", ("e4", "g6", "Nf3", "Bg7")) for i in range(12)]
    rest = [game(100 + i, [move(True), move(False)], "win" if i % 2 else "loss", "black", ("d4", "b6", "c4", "Bb7"))
            for i in range(40)]
    agg = P.aggregate(good + rest)
    row = next(r for r in agg["openings"]["black"] if r["key"] == "1.e4 g6")
    assert row["games"] == 12 and row["score"] == 100.0
    assert any(f["kind"] == "strength" and "1.e4 g6" in f["text"] for f in agg["findings"])
    agg = P.aggregate(good[:5] + rest)  # 5 games: below MIN_GAMES
    assert not any("1.e4 g6" in f["text"] for f in agg["findings"])


def test_conversion_counts_against_the_opponents_rate():
    recs = [game(i, [move(True), move(False)], "win", max_win=90) for i in range(6)]
    recs += [game(10 + i, [move(True), move(False)], "draw", max_win=90) for i in range(2)]
    recs += [game(20 + i, [move(True), move(False)], "loss", min_win=5) for i in range(4)]
    c = P.aggregate(recs)["conversion"]
    assert (c["winning_games"], c["converted"], c["thrown"], c["thrown_draw"]) == (8, 6, 2, 2)
    assert c["opp_winning_games"] == 4 and c["opp_converted_pct"] == 100.0


def test_tactic_rates_per_100_games():
    recs = [game(i, [move(True, al=["hanging"]), move(False)]) for i in range(10)]
    row = P.aggregate(recs)["tactics"]["allowed"][0]
    assert (row["tag"], row["me"], row["opp"]) == ("hanging", 100.0, 0.0)


# ---------------------------------------------------------------- end to end, with the cache

def test_load_builds_and_caches_records(tmp_path, monkeypatch):
    from chessreview.db import DB
    from chessreview.engine import find_stockfish, open_engine
    from chessreview.pgnfile import read_pgn_games
    from chessreview.review import analyze_game
    try:
        find_stockfish()
    except FileNotFoundError:
        pytest.skip("Stockfish not installed")
    db = DB(str(tmp_path / "t.db"))
    g = read_pgn_games((Path(__file__).parent / "data" / "sample.pgn").read_text(), "me_test")[0]
    g["time_class"] = "blitz"
    db.upsert_games([g])
    gid = db.list_games()[0]["id"]
    with open_engine() as engine:
        db.save_review(gid, analyze_game(db.get_game(gid)["pgn"], engine, depth=8))

    recs = P.load(db, "blitz")
    assert len(recs) == 1 and len(recs[0]["moves"]) == 14
    assert {m["ph"] for m in recs[0]["moves"]} <= set(P.PHASES)
    assert recs[0]["outcome"] in ("win", "loss", "draw")

    calls = []
    monkeypatch.setattr(P, "_extract_job", lambda job: calls.append(job) or ("x", "{}"))
    assert P.load(db, "blitz") == recs and calls == []  # cached: nothing rebuilt
    assert P.aggregate(recs)["games"] == 1
