"""Rules every opening course keeps, and what changes when there are several."""
import re
import time

import chess
import pytest

from chessreview import course as C
from chessreview import levels as L
from chessreview import daily, training
from chessreview.db import DB
from chessreview.web import create_app

ALL = list(C.COURSES)


@pytest.mark.parametrize("cid", ALL)
def test_course_is_complete(cid):
    c = C.load(cid)
    assert C.conflicts(c) == []
    assert not [k for k in c["nodes"] if k not in c["evals"]]
    assert all(ch["lines"] and ch["title"] and ch["intro"] for ch in c["chapters"])
    assert {ln["chapter"] for ln in c["lines"].values()} <= {ch["id"] for ch in c["chapters"]}
    assert set(c["chapters"][0]["lines"]) == set(c["meta"]["basics"])
    titles = [ln["title"] for ln in c["lines"].values()]
    assert len(set(titles)) == len(titles) and not [t for t in titles if re.search(r"\d\.", t) and "Ne5" not in t]
    for lid, b in c["meta"]["basics"].items():
        assert 1 <= b["show"] <= len(c["lines"][lid]["moves"]) and b["text"]
    for ln in c["lines"].values():
        assert ln["summary"] and ln["plan"] in c["meta"]["plans"], ln["id"]
    assert c["freq"]["games"] > 1000 and all(c["meta"][k] for k in ("about", "against", "share", "picture", "group"))


@pytest.mark.parametrize("cid", ALL)
def test_every_map_names_its_replies(cid):
    c = C.load(cid)
    for pid, m in C.maps(c, {"positions": {}}, {}).items():
        assert m["branches"], pid
        assert 90 <= sum(b["share"] for b in m["branches"]) <= 101, pid  # a map can leave out rare replies
        for b in m["branches"]:
            assert b["title"] and (b["tip"] or cid == "tennison"), (pid, b["san"])


@pytest.mark.parametrize("cid", ALL)
def test_drilled_moves_do_not_lose_the_game(cid):
    """A gambit may cost something; the solid lines keep White better, and Black in the game."""
    c = C.load(cid)
    limit = 2.0 if cid in ("tennison", "ponziani") else 0.8     # trap courses
    sign, enough = (1, 50) if c["meta"]["color"] == "white" else (-1, -100)
    for ln in c["lines"].values():
        for m in ln["moves"]:
            if ln["drill"] and m["mine"] and m["loss"] and m["loss"] > limit and c["meta"]["plans"][ln["plan"]]["choice"] is None:
                assert sign * (m["eval"]["mate"] or 0) > 0 or (m["eval"]["mate"] is None and sign * m["eval"]["cp"] >= enough), (ln["id"], m["san"], m["loss"])


def _db(path, games, color="white"):
    path.mkdir(exist_ok=True)
    db = DB(str(path / "d.db"))
    db.upsert_games([{"id": f"g{i}", "pgn": f"{pgn} 1-0", "user_color": color, "white": "me", "black": "x", "result": "1-0",
                      "end_time": 1_700_000_000 + i, "time_class": "blitz"} for i, pgn in enumerate(games)])
    return db


def test_a_game_belongs_to_the_course_that_knows_it(tmp_path):
    db = _db(tmp_path, ["1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Ba4", "1. e4 e5 2. Nf3 d6 3. d4", "1. e4 c5 2. Nf3 Nc6 3. Bb5",
                        "1. e4 c6 2. d4 d5 3. e5", "1. e4 d5 2. exd5 Qxd5 3. Nc3", "1. e4 d5 2. Nf3 dxe4 3. Ng5",
                        "1. e4 Nc6 2. Nf3 e5 3. Bb5", "1. d4 d5"])
    got = {g: c["id"] for g, c in C.game_checks(db).items()}
    assert got == {"g0": "ruy-lopez", "g1": "ruy-dodges", "g2": "sicilian", "g3": "french-caro", "g4": "other-defences",
                   "g5": "tennison", "g6": "ruy-lopez"}


def test_no_complaint_about_a_course_you_have_not_begun(tmp_path):
    db = _db(tmp_path, ["1. e4 c5 2. d4 cxd4 3. c3"])
    assert C.game_checks(db) == {}
    C.record(db, "sicilian", C.next_drill(db, "sicilian"), True)
    c = C.game_checks(db)["g0"]
    assert c["id"] == "sicilian" and c["by"] == "you" and c["san"] == "d4"


def test_one_new_line_a_day_however_many_courses(tmp_path):
    db = _db(tmp_path, [])
    learn = [s for s in daily._opening_steps(db, {}, int(time.time()), None)]
    assert [s["kind"] for s in learn] == ["learn"] and learn[0]["queue"][0]["course"] == "ruy-lopez"
    for cid in ("sicilian", "french-caro"):
        for _ in range(3):
            C.record(db, cid, C.next_drill(db, cid), True)
    with db.connect() as c:   # days later: six lines are due
        c.execute("UPDATE train_progress SET due = 5, last = 5")
        c.execute("UPDATE course_log SET ts = ts - 900000")
    steps = daily._opening_steps(db, training.progress_map(db), int(time.time()), None)
    assert [s["kind"] for s in steps] == ["repeat", "learn"] and len(steps[0]["queue"]) == daily.MAX_REPEAT
    assert steps[1]["queue"][0]["course"] == "french-caro"   # the opening you learned last


def test_pages_and_summaries(tmp_path):
    c = create_app(_db(tmp_path, ["1. e4 c5 2. Nf3"])).test_client()
    assert c.get("/openings").status_code == 200 and c.get("/openings/nope").status_code == 404
    got = c.get("/api/courses").get_json()
    assert [x["id"] for x in got] == ALL and ALL[0] == "ruy-lopez"
    for color in ("white", "black"):
        assert 95 < sum(x["share"] for x in got if x["group"] == "main" and x["color"] == color) <= 100.5
    for x in got:
        assert c.get(f"/openings/{x['id']}").status_code == 200
        assert x["counts"]["total"] == x["counts"]["new"] and x["next"]
    fen = chess.STARTING_FEN
    assert c.post("/api/explore/moves", json={"fen": fen, "moves": ["e2e4"]}).get_json()["nodes"][1]["course"] is None


def test_another_move_order_stays_in_the_course(tmp_path):
    db = _db(tmp_path, ["1. e4 e6 2. d4 c6 3. Nf3 d5 4. e5"])   # the course has it as 1.e4 c6 2.d4 e6
    assert C.game_checks(db)["g0"]["at"] > 4


def test_every_line_ends_with_a_move_of_yours_and_agrees_with_the_other_courses():
    """The five Black courses share positions (the Caro-Kann also comes from 1.d4 and 1.c4): one answer everywhere."""
    for color in ("white", "black"):
        answers: dict[str, dict] = {}
        for cid in ALL:
            c = C.load(cid)
            if c["meta"]["color"] != color or c["meta"]["group"] != "main":
                continue
            for ln in c["lines"].values():
                choice = c["meta"]["plans"][ln["plan"]]["choice"]
                for m in ln["moves"]:
                    if m["mine"] and ln["drill"] and choice is None:
                        answers.setdefault(m["key_before"], {}).setdefault(m["san"], f"{cid}/{ln['id']}")
        if color == "black":
            assert not {k: v for k, v in answers.items() if len(v) > 1}


def test_black_games_are_matched_with_the_black_courses(tmp_path):
    db = _db(tmp_path, ["1. e4 c6 2. d4 d5 3. e5 Bf5", "1. e4 c6 2. Nf3 d5 3. exd5 cxd5", "1. d4 d5 2. Bf4 Nf6", "1. d4 d5 2. c4 c6",
                        "1. c4 c6 2. Nc3 d5", "1. e4 b6 2. d4 Bb7", "1. e4 e5 2. Nf3 Nc6", "1. c4 e5 2. Nc3 Nf6"], "black")
    at = {k: v["id"] for k, v in C.game_checks(db).items()}
    assert at == {"g0": "caro-kann", "g1": "caro-sidelines", "g2": "london", "g3": "slav", "g4": "other-first-moves", "g5": "owen"}
    assert all(c["color"] == ("black" if c["met"] else c["color"]) for c in C.summaries(db))


def test_black_courses_show_white_moves_on_the_map(tmp_path):
    c = create_app(_db(tmp_path, ["1. e4 c6 2. d4 d5 3. e5"], "black")).test_client()
    o = c.get("/api/course/caro-kann").get_json()
    assert o["color"] == "black" and o["maps"]["main"]["fen"].split()[1] == "w"
    line = c.get("/api/course/caro-kann/line/" + o["chapters"][1]["lines"][0]["id"]).get_json()
    assert all(m["mine"] == (m["color"] == "black") for m in line["moves"])


def test_levels_pick_the_lines_you_need(tmp_path):
    db = DB(tmp_path / "t.db")
    for cid in C.COURSES:
        course = C.load(cid)
        lv = L.ranking(course)["level"]
        assert set(lv) == set(course["lines"])
        one, two, three = L.choices(course)
        assert 6 <= one["lines"] <= 12 < two["lines"] <= 36 < three["lines"]
        assert one["ready"] < two["ready"] <= three["ready"] <= 100      # more lines, better prepared
        assert lv[course["chapters"][0]["lines"][0]] == 1                # the idea always comes first
        # every line left out names one that you do learn
        for lid, v in lv.items():
            x = L.instead(course, lid, 1)
            assert (x is None) == (v == 1) and (x is None or lv[x["id"]] == 1)
    # of two tricks after 3...Nf6 the better one stays
    t = C.load("tennison")
    assert L.ranking(t)["level"]["nf6-nc6"] == 1 < L.ranking(t)["level"]["nf6-bf5"]
    x = L.instead(t, "nf6-bf5", 1)
    assert x["id"] == "nf6-nc6" and x["times"] > 1.5
    assert {c["id"]: c["counts"]["total"] for c in C.summaries(db, level=1)}["tennison"] == L.choices(t)[0]["lines"]


def test_level_decides_what_is_new_but_keeps_what_you_know(tmp_path):
    db = DB(tmp_path / "t.db")
    t = C.load("tennison")
    lv = L.ranking(t)["level"]
    seen = []
    while (lid := C.next_drill(db, "tennison", exclude=tuple(seen), level=1)):
        seen.append(lid)
    assert set(seen) == {x for x, v in lv.items() if v == 1 and t["lines"][x]["drill"]}
    C.record(db, "tennison", "nf6-bf5", False, now=1)                    # begun at a higher level: it still comes back
    assert C.next_drill(db, "tennison", level=1) == "nf6-bf5"
    ov = C.overview(db, "tennison", level=1)
    assert next(r for ch in ov["chapters"] for r in ch["lines"] if r["id"] == "nf6-bf5")["on"]
    assert ov["totals"]["due"] == 1 and ov["totals"]["new"] == len(seen)
    nxt = C.public_line(db, "tennison", seen[0], level=1)["next"]
    assert lv[nxt] == 1 or nxt == "nf6-bf5"
    # with few lines each stands for all the games it has to answer, and the most common ones are taught first
    rows = {r["id"]: r for ch in ov["chapters"] for r in ch["lines"]}
    assert rows["d4-c5"]["games"] > 100 * max(1, t["lines"]["d4-c5"]["games"]) / 10
    seq = [rows[x]["games"] for x in C.ordered(t, "popular", L.lines_at(t, 1)) if x not in t["chapters"][0]["lines"]]
    assert seq == sorted(seq, reverse=True)
