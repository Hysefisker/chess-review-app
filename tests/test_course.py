"""Opening courses: the Tennison course is consistent, notes, your games, drills and the web API."""
import time

import chess
import pytest

from chessreview import course as C
from chessreview.db import DB


@pytest.fixture(scope="module")
def tennison():
    C._load.cache_clear()
    return C.load("tennison")


def test_every_line_is_legal_and_has_a_title_and_summary(tennison):
    assert len(tennison["lines"]) >= 60
    for ln in tennison["lines"].values():
        assert ln["title"] and ln["summary"], ln["id"]
        assert ln["moves"][0]["san"] == "Nf3", ln["id"]
        assert any(ch["id"] == ln["chapter"] for ch in tennison["chapters"]), ln["id"]


def test_one_answer_per_position_in_the_drills(tennison):
    assert C.conflicts(tennison) == []


def test_every_chapter_has_lines(tennison):
    for ch in tennison["chapters"]:
        assert ch["lines"], ch["id"]


def test_each_plan_plays_its_own_moves(tennison):
    sans = lambda lid: [m["san"] for m in tennison["lines"][lid]["moves"]]  # noqa: E731
    assert sans("nf6-e6-b6")[:7] == ["Nf3", "d5", "e4", "dxe4", "Ng5", "Nf6", "Bc4"]
    for ln in tennison["lines"].values():
        if ln["plan"] == "icbm":
            assert sans(ln["id"])[4:7] == ["Ng5", "Nf6", "d3"]
        elif ln["plan"] == "ne5":
            assert sans(ln["id"])[4] == "Ne5"
        else:
            assert "Ne5" not in sans(ln["id"])[4:5] and sans(ln["id"])[4:7] != ["Ng5", "Nf6", "d3"]


def test_the_course_starts_with_the_two_tricks(tennison):
    start = tennison["chapters"][0]
    assert start["id"] == "start" and start["lines"][:3] == ["intro", "old-trap", "ne5-mate"]
    assert set(start["lines"]) == set(tennison["meta"]["basics"])
    assert tennison["order"][:5] == tennison["popular"][:5] == start["lines"]
    mate = tennison["lines"]["ne5-mate"]["moves"]
    assert C.move_text(mate) == "1.Nf3 d5 2.e4 dxe4 3.Ne5 Nc6 4.Qh5 g6 5.Qg5 f6 6.Bc4 fxg5 7.Bf7#"


def test_lines_have_names_not_moves(tennison):
    import re
    titles = [ln["title"] for ln in tennison["lines"].values()]
    assert len(set(titles)) == len(titles)
    assert [t for t in titles if re.search(r"\d\.|x[a-h]\d|[NBRQK][a-h]?x?[a-h]\d", t) and "Ne5" not in t and "Bf7" not in t] == []


def test_popular_order(tmp_path, tennison):
    games = [tennison["lines"][lid]["games"] for lid in tennison["popular"][5:]]
    assert games == sorted(games, reverse=True) and games[0] > 100
    assert sorted(tennison["popular"]) == sorted(tennison["order"])
    db = DB(str(tmp_path / "o.db"))
    for lid in tennison["chapters"][0]["lines"]:
        if tennison["lines"][lid]["drill"]:
            C.record(db, "tennison", lid, True)
    top = next(lid for lid in tennison["popular"][5:] if tennison["lines"][lid]["drill"])
    assert C.next_drill(db, "tennison", order="popular") == top
    assert C.overview(db, "tennison", "popular")["today"]["new"][0]["id"] == top
    first = next(lid for lid in tennison["order"][5:] if tennison["lines"][lid]["drill"])
    assert C.next_drill(db, "tennison") == first
    i = tennison["popular"].index(top)
    assert C.public_line(db, "tennison", top, "popular")["next"] == tennison["popular"][i + 1]


def test_every_position_has_a_stockfish_evaluation(tennison):
    missing = [k for k in tennison["nodes"] if k not in tennison["evals"]]
    assert missing == []


def test_drilled_moves_are_sound(tennison):
    """No drilled White move after the gambit itself loses more than a pawn against Stockfish's best
    (except in the Bf7 mate, which is a trick and says so)."""
    for ln in tennison["lines"].values():
        if not ln["drill"]:
            continue
        if ln["plan"] == "ne5" and "Qh5" in [m["san"] for m in ln["moves"][6:7]]:
            assert "trick" in ln["moves"][8]["comment"] + ln["summary"] or ln["id"] != "ne5-mate"
            continue
        for m in ln["moves"][3:]:
            if m["mine"] and m["loss"] is not None:
                assert m["loss"] <= 1.0, (ln["id"], m["number"], m["san"], m["loss"], m["best"])


def test_the_famous_trap_is_in_the_course(tennison):
    trap = [ln for ln in tennison["lines"].values()
            if [m["san"] for m in ln["moves"]][:15] ==
            "Nf3 d5 e4 dxe4 Ng5 Nf6 d3 exd3 Bxd3 h6 Nxf7 Kxf7 Bg6+ Kxg6 Qxd8".split()]
    assert trap


def test_describe_moves():
    b = chess.Board()
    assert C.describe(b, chess.Move.from_uci("g1f3")) == "Develops the knight to f3."
    assert C.describe(b, chess.Move.from_uci("e2e4")) == "Pawn to e4. Opens the way out for the bishop on f1."
    b = chess.Board("rnbqkb1r/ppp1pppp/5n2/6N1/2B1p3/8/PPPP1PPP/RNBQK2R w KQkq - 2 4")
    assert C.describe(b, chess.Move.from_uci("c4f7")) == "The bishop takes the pawn on f7. Check."
    b = chess.Board("r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4")
    assert C.describe(b, chess.Move.from_uci("e1g1")).startswith("Castles kingside")


def test_describe_says_why_a_quiet_move_helps():
    def d(moves, san):
        b, prev = chess.Board(), None
        for m in moves.split():
            mv = b.parse_san(m)
            prev = mv if b.is_capture(mv) else None
            b.push(mv)
        return C.describe(b, b.parse_san(san), prev)
    assert d("e4 e5 Nf3", "Nc6") == "Develops the knight to c6. Protects the pawn on e5, which was under attack."
    assert d("Nf3 d5 e4 dxe4", "Ng1") == "The knight goes to g1. It was under attack."
    assert d("e4 d5 exd5", "Qxd5") == "The queen takes back on d5."
    assert d("e4 e5 Nf3 Nc6 Bc4 Nd4 Nxe5 Qg5 Bxf7+", "Kd8") == "The king goes to d8."


def test_move_text():
    moves = [{"color": "white", "number": 1, "san": "Nf3"}, {"color": "black", "number": 1, "san": "d5"},
             {"color": "white", "number": 2, "san": "e4"}]
    assert C.move_text(moves) == "1.Nf3 d5 2.e4"
    assert C.move_text(moves[1:]) == "1...d5 2.e4"


PGN_NC3 = '[White "me"]\n[Black "them"]\n[Result "0-1"]\n\n1. Nf3 d5 2. e4 dxe4 3. Ng5 Nf6 4. Nc3 Bg4 0-1\n'
PGN_D3 = '[White "me"]\n[Black "them"]\n[Result "0-1"]\n\n1. Nf3 d5 2. e4 dxe4 3. Ng5 Nf6 4. d3 Bg4 0-1\n'
PGN_BC4 = '[White "me"]\n[Black "them"]\n[Result "1-0"]\n\n1. Nf3 d5 2. e4 dxe4 3. Ng5 Nf6 4. Bc4 Nc6 5. Bxf7+ 1-0\n'


def _db(tmp_path, extra=()):
    db = DB(str(tmp_path / "c.db"))
    games = [{"id": f"g{i}", "pgn": pgn, "white": "me", "black": "them", "result": res, "user_color": "white",
              "end_time": 1_700_000_000 + i}
             for i, (pgn, res) in enumerate([(PGN_D3, "0-1"), (PGN_D3, "0-1"), (PGN_BC4, "1-0"), *extra])]
    games.append({"id": "b1", "pgn": PGN_D3, "white": "them", "black": "me", "result": "0-1", "user_color": "black"})
    db.upsert_games(games)
    return db


def test_your_games_and_habits(tmp_path, tennison):
    db = _db(tmp_path)
    yg = C.your_games(db, "tennison")
    assert yg["games"] == 3  # the game as Black doesn't count
    k = C.key(chess.Board("rnbqkb1r/ppp1pppp/5n2/6N1/4p3/8/PPPP1PPP/RNBQKB1R w KQkq - 2 4"))
    s = yg["positions"][k]
    assert s["games"] == 3 and s["played"]["d3"]["games"] == 2 and s["played"]["Bc4"]["score"] == 100.0
    assert C.habits(tennison, yg) == []  # 4.d3 is the ICBM gambit, which the course teaches too
    (tmp_path / "2").mkdir()
    hab = C.habits(tennison, C.your_games(_db(tmp_path / "2", [(PGN_NC3, "0-1")] * 3), "tennison"))
    assert hab[0]["you_played"] == "Nc3" and hab[0]["course_move"] == "Bc4" and hab[0]["times"] == 3


def test_drill_order_and_progress(tmp_path, tennison):
    db = DB(str(tmp_path / "p.db"))
    first = C.next_drill(db, "tennison")
    assert first == next(lid for lid in tennison["order"] if tennison["lines"][lid]["drill"])
    C.record(db, "tennison", first, True)
    assert C.next_drill(db, "tennison") != first
    C.record(db, "tennison", first, False)  # wrong: due again in a few minutes, not now
    assert C.next_drill(db, "tennison", exclude=()) != first
    with db.connect() as c:
        c.execute("UPDATE train_progress SET due = ? WHERE item_id = ?", (int(time.time()) - 1, C.item_id("tennison", first)))
    assert C.next_drill(db, "tennison") == first  # due lines come before new ones
    assert C.next_drill(db, "tennison", chapter="d4").startswith("d4")
    with pytest.raises(KeyError):
        C.record(db, "tennison", "nope", True)


def test_course_api(tmp_path):
    from chessreview.web import create_app
    db = _db(tmp_path, [(PGN_NC3, "0-1")] * 2)
    c = create_app(db).test_client()
    assert c.get("/openings").status_code == 200
    ov = c.get("/api/course/tennison").get_json()
    assert ov["your_games"] == 5 and ov["habits"][0]["you_played"] == "Nc3"
    assert ov["popular"] and ov["freq"]["games"] > 1000 and ov["chapters"][0]["lines"][1]["fen"]
    assert sum(len(ch["lines"]) for ch in ov["chapters"]) == len(C.load("tennison")["lines"])
    ln = c.get("/api/course/tennison/line/nf6-e6-b6").get_json()
    assert ln["moves"][6]["san"] == "Bc4" and ln["moves"][6]["legal"] and ln["moves"][5]["legal"]
    assert ln["moves"][6]["your_games"]["games"] == 5
    nxt = c.get("/api/course/tennison/next").get_json()["line"]
    assert c.post("/api/course/tennison/result", json={"line": nxt, "ok": True}).get_json()["box"] == 1
    assert c.get("/api/course/tennison/line/nope").status_code == 404
    assert c.get("/api/course/nope").status_code == 404
    assert c.post("/api/course/tennison/result", json={"line": "nope", "ok": True}).status_code == 404


def test_line_view_data_for_the_board(tmp_path):
    """The draggable board needs legal moves, branches and evals for every position, and the drill log."""
    from chessreview.web import create_app
    db = _db(tmp_path)
    c = create_app(db).test_client()
    ln = c.get("/api/course/tennison/line/nf6-e6-b6").get_json()
    played = ln["moves"][6]["your_games"]["played"]
    assert {p["san"]: p["uci"] for p in played}["d3"] == "d2d3"
    m3 = ln["moves"][3]  # 2...dxe4: Black's choices from here are other lines
    assert m3["eval_before"] and {b["san"] for b in m3["branches"]} >= {"dxe4", "d4"}
    assert m3["branches"][0]["current"] and m3["branches"][0]["line"] == "nf6-e6-b6"
    assert all(b["line"] in C.load("tennison")["lines"] for b in m3["branches"])
    assert len(ln["history"]) == 30 and all(d["n"] == 0 for d in ln["history"])
    c.post("/api/course/tennison/result", json={"line": "nf6-e6-b6", "ok": False})
    c.post("/api/course/tennison/result", json={"line": "nf6-e6-b6", "ok": True})
    ln = c.get("/api/course/tennison/line/nf6-e6-b6").get_json()
    assert ln["history"][-1] == {**ln["history"][-1], "n": 2, "ok": 1}
    ov = c.get("/api/course/tennison").get_json()
    assert ov["history"][-1]["n"] == 2 and ov["drills_done"] == 2
    svg = c.get("/piece/wN.svg")
    assert svg.status_code == 200 and svg.mimetype == "image/svg+xml"
    assert c.get("/piece/xx.svg").status_code == 404


def test_drills_start_where_the_line_begins(tennison):
    for ln in tennison["lines"].values():
        choice = tennison["meta"]["plans"][ln["plan"]]["choice"]
        i = C.drill_start(ln, C.branch_ply(tennison, ln), choice)
        if ln["drill"]:
            least = 4 if ln["id"] == "ne5-mate" else 6 if choice else 10
            assert ln["moves"][i]["mine"] and sum(m["mine"] for m in ln["moves"][i:]) >= least, ln["id"]
            assert choice is None or i > choice  # other plans play something else on that move
    ln = tennison["lines"]["nf6-nc6"]
    assert ln["moves"][C.drill_start(ln, C.branch_ply(tennison, ln))]["san"] == "Bc4"


def test_today_and_missed(tmp_path, tennison):
    db = DB(str(tmp_path / "t.db"))
    first = C.next_drill(db, "tennison")
    t = C.overview(db, "tennison")
    assert t["today"]["due"] == 0 and t["today"]["new"][0]["id"] == first and t["missed"] == []
    C.record(db, "tennison", first, False, now=int(time.time()) - 5 * 86400)  # missed five days ago, so due now
    t = C.overview(db, "tennison")
    assert t["today"]["due"] == 1 and t["today"]["drilled"] == [] and t["missed"][0]["id"] == first
    C.record(db, "tennison", first, True)
    second = C.next_drill(db, "tennison")
    C.record(db, "tennison", second, True)
    t = C.overview(db, "tennison")["today"]
    assert t["drilled"] == sorted([first, second]) and t["new_done"] == 1  # only the second was new today


def test_explore_moves(tmp_path):
    from chessreview.web import create_app
    c = create_app(_db(tmp_path)).test_client()
    fen = C.load("tennison")["lines"]["nf6-nc6"]["moves"][6]["fen"]  # after 4.Bc4
    post = lambda moves, f=fen: c.post("/api/explore/moves", json={"fen": f, "moves": moves, "course": "tennison"})  # noqa: E731
    nodes = post(["a7a5", "c4f7"]).get_json()["nodes"]
    assert [n.get("san") for n in nodes] == [None, "a5", "Bxf7+"] and nodes[2]["check"]
    assert nodes[0]["course"] and not nodes[1]["course"]
    assert post(["e7e6"]).get_json()["nodes"][1]["course"]["at"] == 8  # back in the course
    assert post(["e1e5"]).status_code == 400 and post(["zz"]).status_code == 400
    assert post([], "nonsense").status_code == 400 and post([], "8/8/8/8/8/8/8/8 w - - 0 1").status_code == 400
    mate = post(["f2f3", "e7e5", "g2g4", "d8h4"], chess.STARTING_FEN).get_json()["nodes"][-1]
    assert mate["over"] == {"result": "0-1", "why": "checkmate"} and mate["legal"] == []


def test_explore_without_stockfish(tmp_path):
    from chessreview.web import create_app
    c = create_app(_db(tmp_path), engine_path=str(tmp_path / "none")).test_client()
    assert c.post("/api/explore/analyse", json={"fen": chess.STARTING_FEN}).status_code == 503


def test_why_and_engine_replies(tmp_path):
    from chessreview.engine import find_stockfish
    from chessreview.web import create_app
    try:
        find_stockfish()
    except FileNotFoundError:
        pytest.skip("no Stockfish")
    c = create_app(_db(tmp_path)).test_client()
    why = lambda uci: c.post("/api/course/tennison/why", json={"line": "nf6-nc6", "index": 6, "uci": uci})  # noqa: E731
    r = why("d2d3").get_json()
    assert r["san"] == "d3" and not r["fine"] and r["loss"] > 0.4 and r["reply"]["san"]
    assert r["your_games"] == {"times": 2, "of": 3, "score": 0.0}
    assert "Bc4" not in str(r)  # the drill still waits for it
    assert why("f1c4").status_code == 400 and why("a1a8").status_code == 400
    a = c.post("/api/explore/analyse", json={"fen": chess.STARTING_FEN}).get_json()
    assert len(a["lines"]) == 3 and a["lines"][0]["text"].startswith("1.")
    uci = c.post("/api/explore/reply", json={"fen": chess.STARTING_FEN, "elo": 1350}).get_json()["uci"]
    assert chess.Move.from_uci(uci) in chess.Board().legal_moves


def test_where_a_game_left_the_course(tmp_path, tennison):
    def check(pgn):
        (d := tmp_path / str(len(list(tmp_path.iterdir())))).mkdir()
        return C.check_game(_db(d, [(pgn, "1-0")] * 3), "tennison", "g5")

    c = check("1. Nf3 d5 2. e4 dxe4 3. Ng5 Nf6 4. Nc3 Bg4 *")
    assert (c["by"], c["at"], c["san"], c["number"]) == ("you", 6, "Nc3", 4)
    assert [m["san"] for m in c["moves"]] == ["Bc4", "d3"]     # the solid way first, then the ICBM
    assert (c["times"], c["of"]) == (3, 6)
    ln = tennison["lines"][c["line"]]
    assert ln["drill"] and ln["moves"][c["index"]]["san"] == "Bc4"
    # the usual 1.e4 move order counts too
    assert check("1. e4 d5 2. Nf3 dxe4 3. Ng5 Nf6 4. Nc3 *")["at"] == 6
    c = check("1. Nf3 d5 2. e4 dxe4 3. Ng5 a5 4. Nxe4 *")
    assert (c["by"], c["san"], c["moves"]) == ("opponent", "a5", [])
    assert check("1. Nf3 d5 2. e4 dxe4 3. Ng5 Nf6 *")["by"] == "game"
    line = next(iter(tennison["lines"].values()))
    whole = " ".join(m["san"] for m in line["moves"])
    assert check(whole + " *")["by"] in ("game", "end")
    assert check("1. d4 d5 2. c4 *") is None


def test_course_check_in_the_game_api(tmp_path):
    from chessreview.web import create_app
    db = _db(tmp_path, [("1. Nf3 d5 2. e4 dxe4 3. Ng5 Nf6 4. Nc3 Bg4 *", "0-1"), ("1. d4 d5 *", "1-0")])
    client = create_app(db).test_client()
    games = client.get("/api/games").get_json()
    of = {g["id"]: g["course"] for g in games}
    assert of["g3"]["by"] == "you" and of["g3"]["san"] == "Nc3"
    assert of["g4"] is None                             # another opening
    assert of["b1"]["id"] == "other-first-moves"        # the same game as Black belongs to a Black course
    g = client.get("/api/game/g3").get_json()
    assert g["review"] is None and len(g["moves"]) == 8 and g["moves"][-1]["san"] == "Bg4"  # playable before analysis
    assert g["course"]["at"] == 6
    assert "g3" in [x["id"] for x in client.get("/api/games?around=g3").get_json()]


def test_every_page_has_the_menu_and_settings(tmp_path):
    from chessreview.web import create_app
    client = create_app(_db(tmp_path)).test_client()
    for url in ("/", "/games", "/practice", "/openings", "/progress", "/game/g0"):
        html = client.get(url).get_data(as_text=True)
        assert 'class="rail"' in html and 'id="settings-btn"' in html and "shell.js" in html, url
        assert html.split("</nav>")[0].count(' class="on"') == 1, url
    assert client.get("/train").location == "/practice" and client.get("/patterns").location == "/progress"


def test_openings_are_read_once(tmp_path, monkeypatch):
    """Reading the moves of thousands of games takes seconds, so only new games are read, also after a restart."""
    db = _db(tmp_path)
    assert len(C.game_checks(db)) == 4   # three games as White, and the same moves as Black
    monkeypatch.setattr(C, "_game_moves", lambda pgn: pytest.fail("read again"))
    again = DB(db.path)
    assert C.game_checks(again) == C.game_checks(db)


def test_a_game_from_a_set_up_position_is_in_no_course(tmp_path):
    from chessreview.pgnfile import import_pgn
    from chessreview.web import create_app
    db = DB(str(tmp_path / "f.db"))
    import_pgn(db, '[White "alice"]\n[Black "bob"]\n[Result "1-0"]\n[SetUp "1"]\n[FEN "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1"]\n\n'
                   "1. e4 Kd7 2. e5 Ke6 1-0\n", "alice")
    c = create_app(db).test_client()
    assert [g["course"] for g in c.get("/api/games").get_json()] == [None]
    assert c.get(f"/api/game/{c.get('/api/games').get_json()[0]['id']}").status_code == 200


def test_only_the_first_moves_of_the_main_line_are_read():
    pgn = "1. e4 {[%clk 0:03:00]} (1. d4 d5) 1... e5 $1 " + " ".join(
        f"{i}. {'Nf3' if i % 2 == 0 else 'Ng1'} {'Nc6' if i % 2 == 0 else 'Nb8'}" for i in range(2, 60)) + " *"
    moves = [m.uci() for m in C._game_moves(pgn)]
    assert moves[:4] == ["e2e4", "e7e5", "g1f3", "b8c6"] and len(moves) == C.MAX_GAME_PLIES
