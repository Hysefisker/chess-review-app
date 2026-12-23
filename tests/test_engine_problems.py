"""Stockfish that is missing, blocked, broken, or installed while the app runs."""
import os
import stat
import sys
import time

import chess
import pytest

from chessreview import engine as E
from chessreview import getengine
from chessreview.db import DB
from chessreview.web import create_app

PGN = "1. e4 e5 2. Nf3 Nc6 1-0"
FAKE = r"""#!{python}
import os, sys
left = {dies}
open({log!r}, "a").write("start\n")
for line in sys.stdin:
    line = line.strip()
    if line == "uci": print("id name Fake 1\noption name Threads type spin default 1 min 1 max 8\noption name Hash type spin default 16 min 1 max 4096\noption name MultiPV type spin default 1 min 1 max 9\nuciok")
    elif line == "isready": print("readyok")
    elif line.startswith("position"): pos = line
    elif line.startswith("go"):
        left -= 1
        if left == 0: os._exit(3)
        import chess
        b = chess.Board() if "startpos" in pos else chess.Board(pos.split("fen ")[1].split(" moves")[0])
        for m in (pos.split(" moves ")[1].split() if " moves " in pos else []): b.push_uci(m)
        for i, m in enumerate(list(b.legal_moves)[:3], 1): print(f"info depth 8 multipv {{i}} score cp {{10 - i}} pv {{m.uci()}}")
        print("bestmove", next(iter(b.legal_moves)).uci())
    elif line == "quit": break
    sys.stdout.flush()
"""
pytestmark = pytest.mark.skipif(os.name == "nt", reason="the fake engines are Unix scripts")


@pytest.fixture(autouse=True)
def nothing_installed(tmp_path, monkeypatch):
    monkeypatch.setattr(E, "DATA", tmp_path / "home" / ".chess-review")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("PATH", "/nowhere")
    monkeypatch.delenv("CHESS_REVIEW_STOCKFISH", raising=False)
    monkeypatch.setattr(E, "COMMON_PATHS", [])


def make(path, text=None, dies=0, mode=0o755):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if text is not None else FAKE.format(python=sys.executable, dies=dies, log=str(path) + ".log.txt"))
    path.chmod(mode)
    return str(path)


def starts(path):
    log = path + ".log.txt"
    return open(log).read().count("start") if os.path.exists(log) else 0


def client(tmp_path, n=3, **kw):
    db = DB(str(tmp_path / "t.db"))
    db.upsert_games([{"id": f"g{i}", "pgn": PGN, "user_color": "white", "result": "1-0", "end_time": i} for i in range(n)])
    c = create_app(db, default_depth=8, **kw).test_client()
    c.db = db
    return c


def wait(c, gid, seconds=15):
    end = time.time() + seconds
    while (st := c.get(f"/api/game/{gid}/status").get_json())["state"] not in ("done", "error"):
        assert time.time() < end, st
        time.sleep(0.02)
    return st


def test_where_it_looks(tmp_path):
    with pytest.raises(FileNotFoundError):
        E.find_stockfish()
    base = tmp_path / "home" / ".chess-review" / "engine"
    make(base / "stockfish.tar", "x")
    make(base / "sf" / "stockfish-readme", "x", mode=0o644)
    assert E.candidates() == []
    path = make(base / "sf" / "stockfish-ubuntu-x86-64-avx2")
    assert E.find_stockfish() == path


def test_the_one_of_the_windows_download(tmp_path, monkeypatch):
    comes_with = make(tmp_path / "root" / "engine" / "stockfish")
    monkeypatch.setenv("CHESS_REVIEW_ROOT", str(tmp_path / "root"))
    assert E.candidates() == [comes_with]
    downloaded = make(tmp_path / "home" / ".chess-review" / "engine" / "sf_1" / "stockfish")
    assert E.candidates() == [downloaded, comes_with]
    monkeypatch.setenv("CHESS_REVIEW_STOCKFISH", comes_with)
    assert E.candidates() == [comes_with, downloaded]
    monkeypatch.setenv("CHESS_REVIEW_STOCKFISH", "/nope")
    assert E.candidates() == []


def test_the_app_without_an_engine(tmp_path):
    c = client(tmp_path)
    s = c.get("/api/setup").get_json()["engine"]
    assert s["problem"] == "missing" and not s["found"] and "Openings and drills work" in s["text"]
    for url in ("/", "/games", "/practice", "/openings", "/openings/tennison", "/progress", "/game/g0", "/api/today", "/api/games",
                "/api/practice/queue", "/api/patterns", "/api/train/overview", "/api/courses", "/api/course/tennison", "/api/game/g0"):
        assert c.get(url).status_code == 200, url
    for url in ("/api/game/g0/analyze", "/api/analyze-unreviewed"):
        r = c.post(url, json={})
        assert r.status_code == 503 and r.get_json()["error"] == s["text"]
    assert c.post("/api/explore/analyse", json={"fen": chess.STARTING_FEN}).get_json()["problem"] == "missing"
    assert c.post("/api/explore/moves", json={"fen": chess.STARTING_FEN, "moves": ["e2e4"]}).status_code == 200


def test_nothing_at_all(tmp_path):
    c = client(tmp_path, 0)
    s = c.get("/api/setup").get_json()
    assert s["games"] == 0 and s["analysis"] == {"running": False, "done": 0, "total": 0, "left_s": None} and s["fetch"] is None
    assert s["usernames"] == {"chess.com": None, "lichess": None}
    assert set(s["engine"]["install"]) >= {"state", "percent", "error", "possible"}
    for url in ("/", "/games", "/practice", "/progress", "/api/today", "/api/games", "/api/patterns", "/api/patterns?time_class=all"):
        assert c.get(url).status_code == 200, url
    assert c.post("/api/analyze-unreviewed", json={"limit": 5}).get_json() == {"queued": 0}
    assert c.get("/api/game/nope").get_json() == {"error": "Not found."}


@pytest.mark.parametrize("error,problem", [
    (PermissionError(13, "no"), "blocked"), (FileNotFoundError(2, "no"), "missing"), (OSError(8, "Exec format error"), "blocked")])
def test_what_an_error_means(error, problem):
    assert E.explain(error).problem == problem


def test_windows_codes(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    for code in (5, 225, 1260, 4551):
        e = OSError("blocked")
        e.winerror = code
        text = E.explain(e).text
        assert "Leave the protection on" in text and "download the official Stockfish" in text
        assert "turn off" not in text and "disable" not in text
    import chess.engine
    e = chess.engine.EngineTerminatedError("engine process died unexpectedly (exit code: 3221225501)")
    assert "processor" in E.explain(e).text


def test_one_that_dies_at_once_is_started_once(tmp_path):
    path = make(tmp_path / "stockfish", f"#!/bin/sh\necho start >> {tmp_path}/stockfish.log.txt\nexit 1\n")
    c = client(tmp_path, engine_path=path)
    for _ in range(5):
        s = c.get("/api/setup").get_json()["engine"]
        c.post("/api/analyze-unreviewed", json={})
        c.post("/api/explore/analyse", json={"fen": chess.STARTING_FEN})
    assert s["problem"] == "blocked" and "stopped right after it started" in s["text"]
    assert starts(path) == 1


def test_not_allowed_to_run(tmp_path):
    path = make(tmp_path / "stockfish", mode=stat.S_IRUSR)
    assert client(tmp_path, engine_path=path).get("/api/setup").get_json()["engine"]["problem"] == "blocked"


def test_a_blocked_one_does_not_hide_one_that_works(tmp_path, monkeypatch):
    make(tmp_path / "home" / ".chess-review" / "engine" / "stockfish", "#!/bin/sh\nexit 1\n")
    good = make(tmp_path / "bin" / "stockfish")
    monkeypatch.setattr(E, "COMMON_PATHS", [good])
    c = client(tmp_path)
    assert c.get("/api/setup").get_json()["engine"] | {"install": 0} == {"found": True, "name": "Fake 1", "problem": None, "text": None, "install": 0}
    c.post("/api/game/g0/analyze", json={})
    assert wait(c, "g0")["state"] == "done"


def test_installed_while_the_app_runs(tmp_path, monkeypatch):
    ready = {}
    monkeypatch.setattr(getengine, "register", lambda app, on_ready: ready.update(go=on_ready))
    c = client(tmp_path)
    assert c.get("/api/setup").get_json()["engine"]["problem"] == "missing"
    ready["go"](make(tmp_path / "new" / "stockfish"))
    s = c.get("/api/setup").get_json()["engine"]
    assert s["found"] and s["name"] == "Fake 1" and s["problem"] is None
    assert c.post("/api/analyze-unreviewed", json={"limit": 2}).get_json() == {"queued": 2}
    assert wait(c, "g2")["state"] == wait(c, "g1")["state"] == "done"      # the newest two
    assert c.get("/api/game/g0/status").get_json()["state"] == "idle"
    assert len(c.post("/api/explore/analyse", json={"fen": chess.STARTING_FEN}).get_json()["lines"]) == 3
    s = c.get("/api/setup").get_json()
    assert s["reviewed"] == 2 and s["analysis"] | {"left_s": 0} == {"running": False, "done": 2, "total": 2, "left_s": 0}


def test_installed_by_hand_while_the_app_runs(tmp_path):
    c = client(tmp_path)
    assert c.post("/api/game/g0/analyze", json={}).status_code == 503
    make(tmp_path / "home" / ".chess-review" / "engine" / "stockfish")
    assert c.post("/api/game/g0/analyze", json={}).status_code == 200     # looked again: you asked for it


def test_it_dies_in_the_middle(tmp_path):
    path = make(tmp_path / "stockfish", dies=3)       # every new one gets two positions further
    c = client(tmp_path, engine_path=path)
    c.post("/api/analyze-unreviewed", json={})
    end = wait(c, "g2")
    assert end["state"] == "error" or end["state"] == "done"
    for g in ("g0", "g1", "g2"):
        st = wait(c, g)
        assert st["state"] == "done" or st["error"] == E.STOPPED
    c.post("/api/analyze-unreviewed", json={})        # and again: nothing hangs
    wait(c, "g2")
    assert not c.get("/api/setup").get_json()["analysis"]["running"]
    fen = {"fen": chess.STARTING_FEN}
    for _ in range(6):
        assert c.post("/api/explore/analyse", json=fen).status_code in (200, 503)


def test_blocked_later_stops_the_whole_queue_at_once(tmp_path):
    path = make(tmp_path / "stockfish")
    c = client(tmp_path, 30, engine_path=path)
    assert c.get("/api/setup").get_json()["engine"]["found"]
    make(tmp_path / "stockfish", f"#!/bin/sh\necho start >> {path}.log.txt\nexit 1\n")
    c.post("/api/analyze-unreviewed", json={})
    for i in range(30):
        assert wait(c, f"g{i}")["state"] == "error"
    assert starts(path) <= 4


def test_bad_requests(tmp_path):
    c = client(tmp_path, engine_path=make(tmp_path / "stockfish"))
    assert c.post("/api/analyze-unreviewed", json={"limit": "x"}).status_code == 400
    assert c.post("/api/analyze-unreviewed", json={"limit": -1}).status_code == 400
    assert c.post("/api/game/g0/analyze", json={"depth": "deep"}).status_code == 400
    assert c.post("/api/analyze-unreviewed", json={"limit": 0}).get_json() == {"queued": 0}
