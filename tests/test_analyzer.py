"""The background queue of the web app: several games at once, your own request first, openings shared."""
import threading
import time

import chess
import chess.engine

from chessreview import review as R
from chessreview import web
from chessreview.db import DB


class FakeEngine:
    id = {"name": "fake"}

    def __init__(self, calls):
        self.calls = calls

    def analyse(self, board, limit, multipv=1):
        self.calls.append(board.epd())
        moves = sorted(board.legal_moves, key=str)[:multipv]
        return [{"pv": [m], "score": chess.engine.PovScore(chess.engine.Cp(20 - 5 * i), board.turn), "depth": limit.depth}
                for i, m in enumerate(moves)]

    def close(self):
        pass


def _db(tmp_path, n):
    db = DB(str(tmp_path / "t.db"))
    db.upsert_games([{"id": f"g{i}", "pgn": "1. e4 e5 2. Nf3 Nc6 *", "user_color": "white", "end_time": i} for i in range(n)])
    return db


def _wait(ok, seconds=10):
    end = time.time() + seconds
    while not ok():
        assert time.time() < end, "timed out"
        time.sleep(0.01)


def test_openings_are_analysed_once():
    calls, cache = [], {}
    a = R.analyze_game("1. e4 e5 2. Nf3 Nc6 *", FakeEngine(calls), cache=cache)
    n = len(calls)
    b = R.analyze_game("1. e4 e5 2. Nf3 d6 *", FakeEngine(calls), cache=cache)
    assert n == 5 and len(calls) == 6                       # only the position after 2...d6 is new
    assert a["plies"][:3] == b["plies"][:3] and len(b["plies"]) == 4
    R.analyze_game("1. e4 e5 2. Nf3 d6 *", FakeEngine(calls), depth=12, cache=cache)
    assert len(calls) == 11                                 # another depth is another search


def test_several_games_at_once_and_yours_first(tmp_path, monkeypatch):
    import contextlib
    db, gate, order, lock = _db(tmp_path, 6), threading.Event(), [], threading.Lock()
    running = {"now": 0, "most": 0}

    @contextlib.contextmanager
    def fake_open(path=None, threads=1, hash_mb=128):
        with lock:
            order.append(threads)
            running["now"] += 1
            running["most"] = max(running["most"], running["now"])
        gate.wait(10)
        yield FakeEngine([])
        with lock:
            running["now"] -= 1

    monkeypatch.setattr(web, "open_engine", fake_open)
    an = web.Analyzer(db, None, 4, None, None, workers=2)
    for i in range(5):
        an.enqueue(f"g{i}", 10, bulk=True)
    _wait(lambda: running["now"] == 2)
    assert an.get("g4")["state"] == "queued"
    an.enqueue("g4", 10)                                    # asked for by hand: the next one, with more threads
    assert an.enqueue("g4", 10, bulk=True)["bulk"] is False
    gate.set()
    _wait(lambda: all(an.get(f"g{i}")["state"] == "done" for i in range(5)))
    # both workers become free together, so the game asked for starts third or, side by side with it, fourth
    assert running["most"] == 2 and 4 in order[2:4] and order.count(4) == 1 and len(order) == 5
    assert db.unreviewed_ids() == ["g5"]


def test_a_failing_game_does_not_stop_the_others(tmp_path, monkeypatch):
    import contextlib

    @contextlib.contextmanager
    def fake_open(path=None, threads=1, hash_mb=128):
        yield FakeEngine([])

    db, real = _db(tmp_path, 2), web.analyze_game

    def boom(pgn, *a, **k):
        if not boom.done:
            boom.done = True
            raise ValueError("no moves")
        return real(pgn, *a, **k)
    boom.done = False
    monkeypatch.setattr(web, "open_engine", fake_open)
    monkeypatch.setattr(web, "analyze_game", boom)
    an = web.Analyzer(db, None, 1, None, None, workers=1)
    an.enqueue("g0", 10, bulk=True)
    an.enqueue("g1", 10, bulk=True)
    _wait(lambda: an.get("g1")["state"] == "done")
    assert an.get("g0")["state"] == "error" and an.get("g0")["error"] == "no moves"
