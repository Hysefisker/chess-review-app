"""Course moves in reviews, the story of a game, today's plan, and the pages' data."""
import time

import chess
import pytest

from chessreview import course as C
from chessreview import daily, modes, story, training
from chessreview.db import DB
from chessreview.review import make_eval

EVEN, LOST = make_eval(cp=0), make_eval(cp=-400)


def line(board, ucis, ev):
    b, items = board.copy(), []
    for u in ucis:
        m = chess.Move.from_uci(u)
        items.append({"uci": u, "san": b.san(m), "fen": ""})
        b.push(m)
    return {"uci": ucis[0], "san": items[0]["san"], "eval": ev, "text": "", "line": items}


def review(sans, bad=None, best=None):
    """A review of these moves; the move with index `bad` is a blunder where `best` (uci line) was right."""
    b = chess.Board()
    ev = EVEN
    positions, plies = [{"fen": b.fen(), "eval": ev}], []
    for i, san in enumerate(sans):
        before, mv = b.copy(), b.parse_san(san)
        b.push(mv)
        new = ev if i != bad else (LOST if before.turn == chess.WHITE else make_eval(cp=400))
        white = before.turn == chess.WHITE
        win = lambda e: e["win"] if white else 100 - e["win"]
        reply = next(iter(b.legal_moves), None)
        plies.append({"ply": i + 1, "move_number": before.fullmove_number, "color": "white" if white else "black",
                      "san": san, "uci": mv.uci(), "classification": "blunder" if i == bad else "good",
                      "loss": 0.3 if i == bad else 0.0, "eval_before": ev, "eval_after": new, "win_before": win(ev),
                      "win_after": win(new), "played_rank": None if i == bad else 0,
                      "best": line(before, best if i == bad and best else [mv.uci()], ev), "alternatives": [],
                      "reply": line(b, [reply.uci()], new) if reply else None, "notes": [], "clock": 60.0, "time_spent": 2.0})
        ev = new
        positions.append({"fen": b.fen(), "eval": ev})
    return {"positions": positions, "plies": plies,
            "summary": {c: {"accuracy": 80.0, "counts": {}} for c in ("white", "black")}}


GAMBIT = ["e4", "d5", "Nf3", "dxe4", "Ng5", "Nf6", "Bc4", "e6"]
ME = {"user_color": "white", "white": "me", "black": "them", "result": "0-1", "time_class": "blitz"}


def test_a_gambit_move_is_a_course_move_not_a_mistake():
    r = modes.derive(review(GAMBIT, bad=2, best=["e4d5"]), ME, "blitz")
    p = r["plies"][2]  # 2.Nf3 gives the e-pawn up on purpose
    assert p["classification"] == "course" and p["engine_classification"] == "blunder" and "exd5" in p["notes"][0]
    assert r["summary"]["white"]["counts"]["course"] == 1 and r["summary"]["white"]["counts"]["blunder"] == 0
    assert story.turning_points(r, ME) == []


def test_the_same_move_outside_the_course_is_still_a_mistake():
    assert C.book_plies([], "white") == set()
    r = modes.derive(review(GAMBIT, bad=2, best=["e4d5"]), {**ME, "user_color": "black"}, "blitz")
    assert r["plies"][2]["classification"] == "blunder"   # not your course when you are Black
    r = modes.derive(review([*GAMBIT[:6], "Nxf7", "Kxf7"], bad=6, best=["f1c4"]), ME, "blitz")
    assert r["plies"][6]["classification"] == "blunder"   # 4.Nxf7 isn't taught


def test_turning_point_and_story():
    r = modes.derive(review([*GAMBIT[:6], "Nxf7", "Kxf7"], bad=6, best=["f1c4"]), ME, "standard")
    (t,) = story.turning_points(r, ME)
    assert t["index"] == 6 and t["san"] == "Nxf7" and t["best"] == "Bc4" and t["before"] == 50 and t["after"] < 30
    s = story.tell(r, ME)
    assert s["point"]["index"] == 6 and s["title"].startswith("Nxf7") and s["text"].startswith("Bc4 was better.")
    assert len(s["wins"]) == 9 and s["fen"] == r["positions"][6]["fen"]
    assert story.tell(r, {**ME, "result": "1-0"})["title"].startswith("You won, but Nxf7")
    clean = modes.derive(review(GAMBIT), ME, "blitz")
    assert story.tell(clean, {**ME, "result": "1-0"})["title"] == "A clean win"
    assert "time" in story.tell(clean, {**ME, "termination": "me lost on time"})["title"]


@pytest.fixture
def db(tmp_path):
    db = DB(str(tmp_path / "d.db"))
    sans = [*GAMBIT[:6], "Nxf7", "Kxf7"]
    pgn = "1. e4 d5 2. Nf3 dxe4 3. Ng5 Nf6 4. Nxf7 Kxf7 0-1"
    db.upsert_games([{"id": "g1", "pgn": pgn, **ME, "end_time": 1_700_000_000}, {"id": "g2", "pgn": pgn, **ME, "end_time": 1_600_000_000}])
    db.save_review("g1", {**review(sans, bad=6, best=["f1c4"]), "engine": "x", "depth": 1})
    return db


def test_stories_are_kept_and_only_built_when_asked(db):
    assert story.stories(db, ["g1", "g2"], build=False) == {}
    assert set(story.stories(db, ["g1", "g2"])) == {"g1"}
    assert set(story.stories(db, ["g1"], build=False)) == {"g1"}


def _bank():
    items = {}
    for i, kind in enumerate(["tactic", "safety", "safety"]):
        items[f"{kind}{i}"] = {"id": f"{kind}{i}", "kind": kind, "themes": ["fork"], "game_id": "g1", "ply": 7 if i < 2 else 9,
                               "mine": True, "solved_in_game": False, "win": 50, "win_after": 20, "move_number": 4,
                               "opponent": "them", "priority": i, "color": "white"}
    return {"items": items, "groups": {}, "games": 1}


def test_todays_plan_is_one_list(db):
    bank = _bank()
    t = daily.today(db, bank, None, lambda it: {"id": it["id"]})
    assert t["position"]["item"]["id"] == "tactic0" and t["position"]["point"]["san"] == "Nxf7"
    assert [s["kind"] for s in t["plan"]] == ["moment", "learn"] and not any(s["done"] for s in t["plan"])
    assert t["total"] == 2 and t["unreviewed"] == 1 and t["left"] == 2
    assert daily.today(db, bank, None, lambda it: {"id": it["id"]}, skip=("tactic0",))["position"]["item"]["id"] == "safety2"
    q = daily.queue(db, bank, None)["queue"]
    assert [x["type"] for x in q] == ["exercise", "learn"] and q[1]["line"] == t["plan"][1]["href"].split("=")[1]
    training.record(db, "tactic0", True)
    C.record(db, q[1]["course"], q[1]["line"], True)
    t = daily.today(db, bank, None, lambda it: {"id": it["id"]})
    assert all(s["done"] for s in t["plan"]) and daily.queue(db, bank, None)["queue"] == []
    # two days later the opening line is due again
    with db.connect() as c:
        c.execute("UPDATE train_progress SET due = ?, last = ?", (int(time.time()) - 5, int(time.time()) - 200_000))
    assert [s["kind"] for s in daily.today(db, bank, None, lambda it: {"id": it["id"]})["plan"]][:2] == ["moment", "repeat"]


def test_opening_map_counts_real_games():
    c = C.load("tennison")
    m = C.maps(c, {"positions": {}}, {})
    main = m["main"]
    assert main["text"].endswith("3.Ng5") and main["branches"][0]["san"] == "Nf6" and main["branches"][-1]["san"] is None
    assert 99 <= sum(b["share"] for b in main["branches"]) <= 101
    assert all(b["counts"]["new"] == b["counts"]["total"] for b in main["branches"])
    for pid, x in m.items():
        assert 99 <= sum(b["share"] for b in x["branches"]) <= 101
        assert all(c["lines"][lid]["plan"] == pid for b in x["branches"] for lid in b["lines"])


def test_page_data(db):
    from chessreview.web import create_app
    c = create_app(db).test_client()
    assert c.get("/api/today").get_json()["total"] == 2
    assert c.get("/api/practice/queue").status_code == 200
    g = c.get("/api/game/g1").get_json()["review"]
    assert g["turning_points"][0]["san"] == "Nxf7" and g["story"]["title"]
    assert "g1" in c.get("/api/stories?ids=g1,g2").get_json()
    assert next(x for x in c.get("/api/games").get_json() if x["id"] == "g1")["story"]["wins"]
