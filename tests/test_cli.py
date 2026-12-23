"""Starting the app: no command, a port in use, and an app that already runs."""
import http.server
import json
import socket
import threading

import pytest

from chessreview import cli
from chessreview.db import DB


def test_no_command_opens_the_app(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(cli, "cmd_serve", lambda args, db: seen.append((args.port, args.open, db.path)))
    db = str(tmp_path / "t.db")
    cli.main(["--db", db])
    cli.main(["--db", db, "serve", "--port", "81"])
    assert seen == [(5000, True, db), (81, False, db)]


def _server(page):
    class Page(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(page)

        def log_message(self, *a):
            pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_a_second_start_only_opens_the_browser(monkeypatch, tmp_path, capsys):
    opened, db = [], str(tmp_path / "t.db")
    monkeypatch.setattr(cli.webbrowser, "open", opened.append)
    server = _server(json.dumps({"app": "chess-review", "games": DB(db).mark()}).encode())
    cli.main(["--db", db, "serve", "--open", "--port", str(server.server_port)])
    server.shutdown()
    assert opened == [f"http://127.0.0.1:{server.server_port}/"] and "already running" in capsys.readouterr().out


@pytest.mark.parametrize("page", [b"something else", b'{"app": "chess-review", "games": "of another user"}', b"[]"])
def test_the_next_port_when_another_program_has_it(monkeypatch, tmp_path, page):
    import werkzeug.serving
    got = []

    class Fake:
        serve_forever = server_close = lambda self: None
    monkeypatch.setattr(werkzeug.serving, "make_server", lambda host, port, app, **k: got.append((host, port)) or Fake())
    server = _server(page)
    cli.main(["--db", str(tmp_path / "t.db"), "serve", "--port", str(server.server_port)])
    server.shutdown()
    assert got[0][0] == "127.0.0.1" and server.server_port < got[0][1] < server.server_port + 20


def test_a_database_that_cannot_be_opened(tmp_path):
    (tmp_path / "t.db").write_text("this is not a database, not at all, really")
    with pytest.raises(SystemExit) as e:
        cli.main(["--db", str(tmp_path / "t.db"), "patterns"])
    assert "can't open your games" in str(e.value)


def test_free():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        assert not cli._free(s.getsockname()[1])
