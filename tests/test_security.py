"""Only the app's own pages may use the app."""
import pytest
from flask.testing import FlaskClient

from chessreview.db import DB
from chessreview.web import create_app

NAV = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}


@pytest.fixture
def client(tmp_path):
    app = create_app(DB(str(tmp_path / "t.db")), engine_path=str(tmp_path / "none"))
    return FlaskClient(app, app.response_class)   # without the header that conftest adds


@pytest.mark.parametrize("host,ok", [("127.0.0.1:5000", True), ("localhost:81", True), ("[::1]:5000", True), ("LOCALHOST", True),
                                     ("evil.example", False), ("127.0.0.1.evil.example:5000", False), ("192.168.1.5:5000", False)])
def test_host(client, host, ok):
    r = client.get("/api/setup", headers={"Host": host})
    assert r.status_code == (200 if ok else 403) and r.is_json


def test_other_sites(client):
    get = lambda **h: client.get("/games", headers={k.replace("_", "-"): v for k, v in h.items()}).status_code  # noqa: E731
    assert get(Sec_Fetch_Site="same-origin") == get(Sec_Fetch_Site="none") == 200
    assert client.get("/games", headers={"Sec-Fetch-Site": "cross-site", **NAV}).status_code == 200   # a link to the app
    assert client.get("/games", headers={"Sec-Fetch-Site": "cross-site", **NAV, "Sec-Fetch-Dest": "iframe"}).status_code == 403
    assert get(Sec_Fetch_Site="cross-site", Sec_Fetch_Mode="no-cors") == get(Sec_Fetch_Site="same-site") == 403
    assert get(Origin="https://evil.example") == get(Origin="null") == get(Origin="http://localhost:9999") == 403
    assert get(Origin="http://localhost") == 200


def test_changes_need_the_header(client):
    post = lambda **h: client.post("/api/analyze-unreviewed", json={}, headers=h).status_code  # noqa: E731
    assert post() == 403
    assert post(**{"X-Chess-Review": "1"}) == 200
    assert post(**{"X-Chess-Review": "1", "Sec-Fetch-Site": "cross-site"}) == 403
    assert post(**{"X-Chess-Review": "1", "Sec-Fetch-Site": "cross-site", **NAV}) == 403


def test_headers_and_size(client, monkeypatch):
    r = client.get("/")
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"] and r.headers["X-Content-Type-Options"] == "nosniff"
    from chessreview import security
    monkeypatch.setattr(security, "MAX_BYTES", 1000)
    r = client.post("/api/import", json={"pgn": "x" * 5000}, headers={"X-Chess-Review": "1"})
    assert r.status_code == 413 and "too big" in r.get_json()["error"]
