"""Getting games from Lichess, against a small server that answers as their documentation says."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from chessreview import lichess, patterns, story
from chessreview.chesscom import FetchError, clean_name
from chessreview.db import DB
from chessreview.review import parse_pgn, parse_time_control
from chessreview.web import create_app

PGN = """[Event "rated blitz game"]
[Site "https://lichess.org/{id}"]
[Date "2026.11.03"]
[White "Alice"]
[Black "bob"]
[Result "0-1"]
[UTCDate "2026.11.03"]
[UTCTime "20:16:35"]
[WhiteElo "1500"]
[BlackElo "1510"]
[Variant "Standard"]
[TimeControl "180+2"]
[ECO "C20"]
[Opening "King's Pawn Game"]
[Termination "Time forfeit"]

1. e4 {{ [%clk 0:03:00] }} 1... e5 {{ [%clk 0:03:00] }} 2. Nf3 {{ [%clk 0:02:55] }} 0-1


"""


def raw(gid="abcd1234", **over):
    out = {"id": gid, "rated": True, "variant": "standard", "speed": "blitz", "perf": "blitz", "createdAt": 1793736995000,
           "lastMoveAt": 1793737195000, "status": "outoftime", "winner": "black",
           "players": {"white": {"user": {"name": "Alice", "id": "alice"}, "rating": 1500},
                       "black": {"user": {"name": "bob", "id": "bob"}, "rating": 1510}},
           "opening": {"eco": "C20", "name": "King's Pawn Game", "ply": 2}, "moves": "e4 e5 Nf3",
           "clock": {"initial": 180, "increment": 2, "totalTime": 260}, "pgn": PGN.format(id=gid)}
    out.update(over)
    return out


@pytest.fixture
def site(monkeypatch):
    """`games` is what it sends; `code` another answer; `cut` breaks the line after that many games."""
    class State:
        games, code, cut, asked = [], 200, None, []

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            State.asked.append((self.path, dict(self.headers)))
            self.send_response(State.code)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            for g in State.games[:State.cut] if State.code == 200 else ():
                line = json.dumps(g).encode() + b"\n"
                self.wfile.write(b"%x\r\n%s\r\n" % (len(line), line))
            if State.cut is None:
                self.wfile.write(b"0\r\n\r\n")
            self.close_connection = True

        def log_message(self, *a):
            pass

    State.asked = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(lichess, "API", f"http://127.0.0.1:{server.server_port}/api")
    yield State
    server.shutdown()
    server.server_close()


def test_normalize():
    g = lichess.normalize(raw(), "ALICE")
    assert (g["id"], g["source"], g["user_color"], g["result"]) == ("lichess-abcd1234", "lichess", "white", "0-1")
    assert (g["termination"], g["time_class"], g["time_control"], g["end_time"]) == ("timeout", "blitz", "180+2", 1793737195)
    assert parse_time_control(g["time_control"]) == (180, 2)
    assert next(iter(parse_pgn(g["pgn"]).mainline())).clock() == 180
    n = lambda **k: lichess.normalize(raw(**k), "bob")  # noqa: E731
    assert [n(speed=s)["time_class"] for s in ("ultraBullet", "classical", "correspondence")] == ["bullet", "rapid", "daily"]
    assert n(speed="correspondence", clock=None, daysPerTurn=3)["time_control"] == "1/259200"
    assert n(winner=None)["termination"] == "timevsinsufficient" and n(winner=None, status="draw")["result"] == "1/2-1/2"
    for bad in ({"variant": "chess960"}, {"variant": "fromPosition"}, {"status": "aborted"}, {"status": "started"},
                {"moves": ""}, {"status": "unknownFinish", "winner": None}, {"pgn": None}):
        assert n(**bad) is None, bad
    ai = n(players={"white": {"aiLevel": 3}, "black": raw()["players"]["black"]})
    assert ai["white"] == "Stockfish level 3" and ai["user_color"] == "black"
    assert n(players={"white": {}, "black": raw()["players"]["black"]})["white"] == "Anonymous"


def test_the_request(site):
    site.games = [raw(f"abcd{i:04}") for i in range(250)] + [raw("var00000", variant="atomic")]
    sizes = [len(b) for b in lichess.batches("Alice", 3)]
    assert sizes == [100, 100, 50]
    path, headers = site.asked[0]
    query = parse_qs(urlsplit(path).query)
    assert urlsplit(path).path == "/api/games/user/Alice" and headers["Accept"] == "application/x-ndjson"
    assert query["pgnInJson"] == query["clocks"] == ["true"] and "atomic" not in query["perfType"][0]
    assert len(query["since"][0]) == 13
    list(lichess.batches("Alice", None))
    assert "since" not in parse_qs(urlsplit(site.asked[1][0]).query)


def test_what_can_go_wrong(site, monkeypatch):
    def fail(name="alice"):
        with pytest.raises(FetchError) as e:
            lichess.fetch_games(name)
        return e.value.code, str(e.value)
    site.code = 404
    assert fail("nobody") == (404, "There is no player called nobody on Lichess. Check the spelling.")
    site.code = 429
    code, text = fail()
    assert code == 429 and "Wait a minute" in text
    site.code = 500
    assert fail()[0] == 502
    asked = len(site.asked)
    assert fail("../../account")[0] == 404 and fail("a b")[0] == 404 and len(site.asked) == asked   # not even asked
    monkeypatch.setattr(lichess, "API", "http://127.0.0.1:1/api")
    assert "Check your internet connection" in fail()[1]


def test_fetch_through_the_app(site, tmp_path):
    db = DB(str(tmp_path / "t.db"))
    c = create_app(db, engine_path=str(tmp_path / "none")).test_client()
    site.games = [raw(f"abcd{i:04}") for i in range(130)]
    r = c.post("/api/fetch", json={"username": "https://lichess.org/@/Alice", "source": "lichess", "months": "all"})
    assert r.get_json() == {"found": 130, "new": 130, "more": False}
    assert c.post("/api/fetch", json={"username": "Alice", "source": "lichess"}).get_json()["new"] == 0
    s = c.get("/api/setup").get_json()
    assert s["usernames"] == {"chess.com": None, "lichess": "Alice"} and s["games"] == s["unreviewed"] == 130
    # the line breaks: what came in is kept
    site.games, site.cut = [raw(f"wxyz{i:04}") for i in range(130)], 120
    r = c.post("/api/fetch", json={"username": "Alice", "source": "lichess"})
    assert r.status_code == 502 and r.get_json()["new"] == 120 and "120 games that came in are saved" in r.get_json()["error"]
    site.code = 404
    r = c.post("/api/fetch", json={"username": "nobody", "source": "lichess"})
    assert r.status_code == 404 and c.get("/api/setup").get_json()["usernames"]["lichess"] == "Alice"
    assert c.post("/api/fetch", json={"username": " "}).status_code == 400
    assert c.post("/api/fetch", json={"username": "a", "source": "other"}).status_code == 400
    assert c.post("/api/fetch", json={"username": "a", "months": "many"}).status_code == 400
    assert c.post("/api/fetch", json=["a"]).status_code == 400


def test_two_tabs(tmp_path, monkeypatch):
    go, runs = threading.Event(), []

    def slow(name, months):
        runs.append(name)
        go.wait(10)
        yield [lichess.normalize(raw(), name)]
    monkeypatch.setattr(lichess, "batches", slow)
    app = create_app(DB(str(tmp_path / "t.db")), engine_path=str(tmp_path / "none"))
    answers = []
    ask = lambda name: answers.append(app.test_client().post("/api/fetch", json={"username": name, "source": "lichess"}))  # noqa: E731
    tabs = [threading.Thread(target=ask, args=("alice",)) for _ in range(2)]
    [t.start() for t in tabs]
    while not runs:
        pass
    ask("bob")
    assert answers[0].status_code == 409 and "Still getting the games of alice" in answers[0].get_json()["error"]
    assert app.test_client().get("/api/setup").get_json()["fetch"]["running"]
    go.set()
    [t.join() for t in tabs]
    assert runs == ["alice"] and [a.get_json()["new"] for a in answers[1:]] == [1, 1]


def test_clean_name():
    for text in ("alice", " @alice ", "https://www.chess.com/member/alice", "lichess.org/@/alice/", "https://lichess.org/@/alice?x=1"):
        assert clean_name(text) == "alice"


def test_a_lichess_game_in_the_story_and_the_patterns():
    g = lichess.normalize(raw(), "alice")
    assert story._on_time(g)
    assert patterns._opening(g["pgn"])["name"] == "King's Pawn Game"
