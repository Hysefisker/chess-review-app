from pathlib import Path

from chessreview import chesscom
from chessreview.db import DB
from chessreview.pgnfile import read_pgn_games
from chessreview.web import create_app

SAMPLE = (Path(__file__).parent / "data" / "sample.pgn").read_text()


def test_read_pgn_games():
    games = read_pgn_games(SAMPLE, username="ME_TEST")
    assert len(games) == 2
    g = games[0]
    assert g["white"] == "me_test" and g["user_color"] == "white"
    assert g["white_elo"] == 1200 and g["time_control"] == "180+2"
    assert g["pgn"].startswith("[Event") and g["pgn"].endswith("0-1")
    assert games[1]["user_color"] is None
    assert games[0]["id"] != games[1]["id"]


def chesscom_raw(**over):
    raw = {
        "url": "https://www.chess.com/game/live/123", "uuid": "abc-123", "pgn": SAMPLE.split("\n\n[Event")[0],
        "time_control": "180+2", "time_class": "blitz", "rules": "chess", "rated": True, "end_time": 1763661911,
        "white": {"username": "Me_Test", "rating": 1200, "result": "checkmated"},
        "black": {"username": "opponent1", "rating": 1215, "result": "win"},
        "accuracies": {"white": 61.2, "black": 90.4},
    }
    raw.update(over)
    return raw


def test_normalize_chesscom_game():
    g = chesscom.normalize(chesscom_raw(), "me_test")
    assert g["id"] == "abc-123" and g["user_color"] == "white"
    assert g["result"] == "0-1" and g["termination"] == "checkmated"
    assert g["cc_acc_white"] == 61.2
    assert chesscom.normalize(chesscom_raw(rules="chess960"), "me_test") is None


def test_fetch_games_uses_recent_archives(monkeypatch):
    calls = []

    def fake_get(url, retries=3):
        calls.append(url)
        if url.endswith("/archives"):
            return {"archives": [f"{chesscom.API}/player/me_test/games/2026/{m:02d}" for m in (9, 10, 11)]}
        return {"games": [chesscom_raw(uuid=url[-2:])]}

    monkeypatch.setattr(chesscom, "_get_json", fake_get)
    games = chesscom.fetch_games("Me_Test", months=2)
    assert [g["id"] for g in games] == ["10", "11"]
    assert calls[0] == f"{chesscom.API}/player/me_test/games/archives"


def test_db_upsert_is_idempotent(tmp_path):
    db = DB(str(tmp_path / "t.db"))
    games = read_pgn_games(SAMPLE, "me_test")
    assert db.upsert_games(games) == 2
    assert db.upsert_games(games) == 0
    assert len(db.unreviewed_ids()) == 2
    db.set_setting("username", "me_test")
    assert db.get_setting("username") == "me_test"


def test_a_rating_the_database_cannot_store(tmp_path):
    db = DB(str(tmp_path / "t.db"))
    games = read_pgn_games(SAMPLE.replace('"1200"', f'"{"9" * 30}"'), username="me_test")
    assert db.upsert_games(games) == 2 and games[0]["white_elo"] is None


def test_a_game_from_another_position_does_not_stop_the_pages(tmp_path):
    """1.e4 is legal in both, what follows is not: this made the lists of games and openings fail for good."""
    pgn = ('[White "alice"]\n[Black "bob"]\n[Result "0-1"]\n[SetUp "1"]\n'
           '[FEN "rnbqkbnr/pppp1ppp/4p3/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"]\n\n1. e4 e5 0-1\n')
    db = DB(str(tmp_path / "t.db"))
    db.upsert_games(read_pgn_games(pgn, username="alice"))
    client = create_app(db).test_client()
    for url in ("/api/games", "/api/courses", f"/api/game/{db.list_games()[0]['id']}"):
        assert client.get(url).status_code == 200, url
