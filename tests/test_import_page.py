"""Games from a PGN file, through the page: who is you, odd files, and games we already have."""
import pytest

from chessreview import chesscom
from chessreview.db import DB, game_key
from chessreview.pgnfile import decode, read_pgn
from chessreview.web import create_app


def pgn(white, black, moves="1. e4 e5 2. Nf3", **tags):
    head = "".join(f'[{k} "{v}"]\n' for k, v in {"White": white, "Black": black, "Result": "1-0", **tags}.items())
    return f"{head}\n{moves} 1-0\n\n"


FILE = pgn("Alice", "x") + pgn("y", "alice", "1. d4 d5") + pgn("Alice", "bob", "1. c4 e5")


@pytest.fixture
def app(tmp_path):
    db = DB(str(tmp_path / "t.db"))
    c = create_app(db, engine_path=str(tmp_path / "none")).test_client()
    c.db = db
    c.send = lambda text, name=None: c.post("/api/import", json={"pgn": text, "username": name})
    c.colours = lambda: sorted(((g["white"], g["user_color"]) for g in db.list_games()), key=str)
    return c


def test_your_name(app):
    r = app.send(FILE, " ALICE ").get_json()
    assert (r["found"], r["new"], r["you"], r["text"]) == (3, 3, "Alice", None)
    assert app.colours() == [("Alice", "white"), ("Alice", "white"), ("y", "black")]
    assert app.send(FILE, "alice").get_json()["new"] == 0
    assert app.send(pgn("q", "Alice", "1. b3")).get_json()["you"] == "Alice"     # remembered


def test_a_name_from_the_sites(app):
    app.db.set_setting("username:lichess", "BOB")
    assert app.send(FILE).get_json()["you"] == "bob"
    assert app.colours().count(("Alice", "black")) == 1


def test_a_guess_and_putting_it_right(app):
    r = app.send(FILE, "carol").get_json()
    assert r["you"] == "Alice" and "No game has the name carol" in r["text"] and "We think you are Alice" in r["text"]
    r = app.send(FILE, "bob").get_json()                    # no: I am bob
    assert r["new"] == 0 and r["text"] is None and app.colours().count(("Alice", "black")) == 1


def test_no_idea(app):
    one = pgn("a", "b")
    r = app.send(one).get_json()
    assert r["you"] is None and "We don't know which player is you" in r["text"] and app.colours() == [("a", None)]
    assert app.send(pgn("a", "b") + pgn("b", "a", "1. d4")).get_json()["you"] is None
    app.send(one, "b")
    assert ("a", "black") in app.colours()


@pytest.mark.parametrize("text,says", [("", "empty"), (" \n", "empty"), ("\ufeff", "empty"), ("hello there\nthis is a letter", "No chess games"),
                                       ("\x00\x01PK\x03\x04" * 50, "No chess games"), (pgn("a", "b", "1. e4 Ke2"), "only variants"),
                                       (pgn("a", "b", Variant="Atomic"), "only variants")])
def test_odd_files(app, text, says):
    r = app.send(text)
    assert r.status_code == 400 and says in r.get_json()["error"]


def test_not_a_text(app):
    for body in ({}, {"pgn": 5}, [1], "x"):
        assert app.post("/api/import", json=body).status_code == 400


def test_encodings_and_line_ends(app):
    text = pgn("Jos\u00e9", "M\u00fcller")
    for data in (text.encode("utf-8-sig"), text.encode("cp1252"), text.encode("utf-16"), text.replace("\n", "\r\n").encode()):
        assert read_pgn(decode(data))[0][0]["white"] == "Jos\u00e9"
    assert app.send("\ufeff" + text.replace("\n", "\r"), "jos\u00e9").get_json()["you"] == "Jos\u00e9"
    assert app.send(pgn("half \ud800", "z")).status_code == 200


def test_one_bad_game_does_not_stop_the_rest(app):
    r = app.send(pgn("alice", "b", "1. e4 e4") + FILE, "alice").get_json()
    assert r["found"] == 3 and "1 game left out" in r["text"]


def test_time_class():
    tc = lambda **t: read_pgn(pgn("a", "b", **t))[0][0]["time_class"]  # noqa: E731
    site = {"Site": "https://lichess.org/abcd1234"}
    assert tc(TimeControl="180+0") == "blitz" and tc(TimeControl="60") == "bullet" and tc(TimeControl="600+5") == "rapid"
    assert tc(TimeControl="1/86400") == "daily" and tc() is None and tc(TimeControl="40/7200:3600") is None
    assert tc(TimeControl="480+0", Event="Rated rapid game", **site) == "rapid" and tc(TimeControl="-", Event="rated correspondence game", **site) == "daily"


def test_the_same_game_from_the_site_and_from_a_file(app):
    assert game_key("https://www.chess.com/game/live/123") == game_key("https://www.chess.com/live/game/123") == "123"
    assert game_key("https://lichess.org/abcd1234") == game_key("https://lichess.org/game/abcd1234/black") == game_key("https://lichess.org/abcd1234wxyz")
    assert game_key("https://lichess.org/analysis") is None and game_key("https://example.com/club") is None and game_key(None) is None
    app.send(pgn("alice", "b", Link="https://www.chess.com/game/live/123"), "alice")
    app.db.upsert_games([{"id": "uuid", "url": "https://www.chess.com/game/live/123", "pgn": "1. e4 *", "user_color": "white"}])
    assert len(app.db.list_games()) == 1
    app.send(pgn("alice", "b", Site="https://lichess.org/abcd1234"), "alice")
    assert app.db.get_game("lichess-abcd1234")
    # the site of a club is not the address of a game
    app.send(pgn("alice", "c", "1. a3", Site="https://club.example") + pgn("alice", "d", "1. a4", Site="https://club.example"), "alice")
    assert len(app.db.list_games()) == 4


def test_unknown_player_and_offline_on_chess_com(app, monkeypatch):
    import io
    import urllib.error
    import urllib.request
    monkeypatch.setattr(chesscom.time, "sleep", lambda s: None)

    def answer(e):
        def fake(req, timeout=None):
            raise e
        monkeypatch.setattr(urllib.request, "urlopen", fake)
        r = app.post("/api/fetch", json={"username": "no body/x"})
        return r.status_code, r.get_json()["error"]
    code, text = answer(urllib.error.HTTPError("u", 404, "", {}, io.BytesIO()))
    assert code == 404 and "no player called no body/x" in text
    assert answer(urllib.error.HTTPError("u", 429, "", {}, io.BytesIO()))[0] == 429
    for e in (urllib.error.URLError("no name"), TimeoutError(), ConnectionResetError()):
        assert answer(e) == (502, "Could not reach Chess.com. Check your internet connection and try again.")
    assert app.get("/api/setup").get_json()["usernames"]["chess.com"] is None


def test_the_old_username_setting(app):
    app.db.set_setting("username", "alice")
    assert app.get("/api/setup").get_json()["usernames"] == {"chess.com": "alice", "lichess": None}
