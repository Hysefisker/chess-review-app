"""Downloading Stockfish, updating an installed copy (and going back when the new version is broken), the installers."""
import functools
import hashlib
import http.client
import http.server
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request
from pathlib import Path

import pytest
from flask import Flask

from chessreview import __version__, download, getengine, update

ROOT = Path(__file__).resolve().parent.parent


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


@pytest.fixture
def server(tmp_path):
    folder = tmp_path / "server"
    folder.mkdir()
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(folder)))
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield folder, f"http://127.0.0.1:{s.server_port}"
    s.shutdown()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def wait(check, seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        if (r := check()):
            return r
        time.sleep(0.1)
    raise AssertionError("took too long")


# ---- downloads

def test_download_checks_the_sum(server, tmp_path):
    folder, url = server
    (folder / "f").write_bytes(b"hello")
    seen = []
    download.download(url + "/f", tmp_path / "out" / "f", sha(b"hello"), lambda *a: seen.append(a))
    assert (tmp_path / "out" / "f").read_bytes() == b"hello" and seen == [(5, 5)]
    with pytest.raises(download.DownloadError, match="not the expected one"):
        download.download(url + "/f", tmp_path / "out" / "g", sha(b"other"))
    with pytest.raises(download.DownloadError, match="404"):
        download.download(url + "/nothing", tmp_path / "out" / "g", sha(b""))
    assert [p.name for p in (tmp_path / "out").iterdir()] == ["f"]


# ---- Stockfish

FAKE = b"#!/bin/sh\necho uciok\n"
posix = pytest.mark.skipif(os.name == "nt", reason="the fake engine is a shell script")


@pytest.fixture
def engine(server, tmp_path, monkeypatch):
    """A release server with a tiny Stockfish; engine(program) puts one there."""
    folder, url = server
    monkeypatch.setattr(getengine, "ENGINES", tmp_path / "engine")
    monkeypatch.setattr(getengine, "_job", {"state": "idle", "percent": None, "error": None})
    monkeypatch.setenv("CHESS_REVIEW_ENGINE_URL", url)

    def offer(program=FAKE, extra=()):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as t:
            for name, data in [("stockfish/stockfish-test", program), ("stockfish/Copying.txt", b"GPL"),
                               ("stockfish/src/stockfish-evil", b"x"), *extra]:
                info = tarfile.TarInfo(name)
                info.size = len(data)
                t.addfile(info, io.BytesIO(data))
        (folder / "sf.tar.gz").write_bytes(buf.getvalue())
        monkeypatch.setattr(getengine, "asset", lambda: ("sf.tar.gz", sha(buf.getvalue())))
    return offer


def test_every_system_has_a_pinned_stockfish():
    assert {s for s, _ in getengine.FILES} == {"windows", "darwin", "linux"}
    assert all(re.fullmatch("[0-9a-f]{64}", h) for _, h in getengine.FILES.values())


@posix
def test_install_stockfish(engine):
    engine(extra=[("../../outside", b"x"), ("stockfish/../../stockfish-out", b"x")])
    app, ready = Flask("t"), []
    getengine.register(app, ready.append)
    assert app.test_client().post("/api/engine/install", json={}).json["state"] in ("running", "done")
    wait(lambda: getengine.status()["state"] != "running")
    assert getengine.status() == {"state": "done", "percent": 100, "error": None, "possible": True}
    assert ready == [getengine.installed()] and os.access(ready[0], os.X_OK)
    kept = {p.name for p in getengine.ENGINES.rglob("*")}
    assert kept == {"sf_19", "stockfish-test", "Copying.txt"}


@posix
@pytest.mark.parametrize("program, text", [(b"#!/bin/sh\necho no\n", "does not start"), (b"not a program", "does not start")])
def test_broken_stockfish_is_not_kept(engine, program, text):
    engine(program)
    getengine.start(lambda p: pytest.fail("not ready"))
    wait(lambda: getengine.status()["state"] == "error")
    assert text in getengine.status()["error"] and getengine.installed() is None
    assert list(getengine.ENGINES.iterdir()) == []


def test_no_stockfish_for_this_computer(monkeypatch):
    monkeypatch.setattr(getengine, "asset", lambda: None)
    assert getengine.status()["possible"] is False
    with pytest.raises(download.DownloadError, match="no ready-made"):
        getengine.install()


def test_one_download_at_a_time(monkeypatch):
    monkeypatch.setattr(getengine, "_job", {"state": "idle", "percent": None, "error": None})
    go, calls = threading.Event(), []
    monkeypatch.setattr(getengine, "install", lambda progress: calls.append(1) or go.wait(10) and "sf")
    getengine.start(lambda p: None)
    assert getengine.start(lambda p: None)["state"] == "running"
    go.set()
    wait(lambda: getengine.status()["state"] == "done")
    assert calls == [1]


# ---- is there an update

def test_version_order():
    order = ["nonsense", "0.9", "v1.0", "1.0.1", "1.2", "1.10.0", "2"]
    assert sorted(order, key=update.parse) == order
    assert update.parse("1.0.0") == update.parse("v1.0") and update.parse("1.1-beta") == (0,) == update.parse(None)


@pytest.fixture
def client(server, tmp_path, monkeypatch):
    folder, url = server
    monkeypatch.setattr(update, "CACHE", tmp_path / "home" / "update.json")
    monkeypatch.setenv("CHESS_REVIEW_DOWNLOADS", url)
    monkeypatch.delenv("CHESS_REVIEW_NO_UPDATE_CHECK", raising=False)
    monkeypatch.delenv("CHESS_REVIEW_ROOT", raising=False)
    app = Flask("t")
    update.register(app)
    return app.test_client()


def test_update_is_found_and_remembered(client, server):
    folder, _ = server
    (folder / "release.json").write_text(json.dumps({"version": "99.0", "notes": "New.", "app": {"name": "a.zip", "sha256": "0"}}))
    first = client.get("/api/update").json      # never waits for the check
    assert first["can_quit"] and first["version"] == __version__ and first["error"] is None
    wait(lambda: client.get("/api/update").json["available"])
    (folder / "release.json").unlink()          # asked once a day only
    r = client.get("/api/update").json
    assert (r["latest"], r["notes"], r["can_install"]) == ("99.0", "New.", False)
    assert client.post("/api/update/install", json={}).status_code == 400   # runs from source: can't replace itself


def test_no_release_is_no_error(client):
    client.get("/api/update")
    again = wait(lambda: update.CACHE.is_file() and json.loads(update.CACHE.read_text())["again"])
    assert 3000 < again - time.time() <= 3600
    r = client.get("/api/update").json
    assert r["available"] is False and r["error"] is None


def test_checks_can_be_turned_off(client, monkeypatch):
    monkeypatch.setenv("CHESS_REVIEW_NO_UPDATE_CHECK", "1")
    client.get("/api/update")
    time.sleep(0.3)
    assert not update.CACHE.exists()


# ---- a whole update, with the real launcher and the real app

class Installed:
    """An installed copy in a folder, and a server with releases for it."""

    def __init__(self, tmp_path, folder, url):
        self.root, self.home, self.server = tmp_path / "an app", tmp_path / "home", folder
        self.env = {**os.environ, "CHESS_REVIEW_HOME": str(self.home), "CHESS_REVIEW_DOWNLOADS": url,
                    "CHESS_REVIEW_NO_BROWSER": "1", "CHESS_REVIEW_START_S": "40"}
        self.env.pop("CHESS_REVIEW_DB", None)
        self.env.pop("CHESS_REVIEW_NO_UPDATE_CHECK", None)
        self.version(self.root / "app-1.0.0", "1.0.0")
        shutil.copy(ROOT / "packaging" / "launch.py", self.root)
        (self.root / "installed.json").write_text("{}")
        (self.root / "current.txt").write_text("app-1.0.0")

    @staticmethod
    def version(folder, version, broken=False):
        shutil.copytree(ROOT / "chessreview", folder / "chessreview", ignore=shutil.ignore_patterns("__pycache__"))
        init = folder / "chessreview" / "__init__.py"
        init.write_text(re.sub(r'__version__ = .*', f'__version__ = "{version}"', init.read_text(encoding="utf-8")), encoding="utf-8")
        if broken:
            (folder / "chessreview" / "web.py").write_text("raise RuntimeError('broken on purpose')")

    def release(self, version, broken=False, wrong_sum=False, cut=False):
        work = self.server.parent / f"work-{version}"
        self.version(work, version, broken)
        shutil.make_archive(str(self.server / "ChessReview-app"), "zip", work)
        f = self.server / "ChessReview-app.zip"
        data = f.read_bytes()
        if cut:
            f.write_bytes(data[:len(data) // 2])
        (self.server / "release.json").write_text(json.dumps({
            "version": version, "notes": "", "app": {"name": f.name, "sha256": "0" * 64 if wrong_sum else sha(data)}}))

    def launch(self, *args):
        r = subprocess.run([sys.executable, "-I", str(self.root / "launch.py"), *args], env=self.env, timeout=90,
                           stdout=subprocess.PIPE, text=True)
        return r.stdout.strip()

    def ask(self, path, post=False):
        q = urllib.request.Request(self.url + path, data=b"{}" if post else None,
                                   headers={"X-Chess-Review": "1", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(q, timeout=20) as r:
                return json.load(r)
        except (OSError, http.client.HTTPException):    # it stops or restarts
            return {}

    def __enter__(self):
        self.url = self.launch().rstrip("/")
        assert self.url.startswith("http://127.0.0.1:")
        return self

    def __exit__(self, *exc):
        self.launch("--quit")

    def update(self):
        assert self.ask("/api/update/install", post=True) == {"started": True}

    def versions(self):
        return sorted(p.name for p in self.root.glob("app-*"))


@pytest.fixture
def installed(tmp_path, server):
    with Installed(tmp_path, *server) as i:
        yield i


def test_update_and_quit(installed):
    assert installed.launch() == installed.url + "/"        # a second click: the same app
    mine = installed.root / "app-pictures"                  # the zip was unpacked between other files
    mine.mkdir()
    (mine / "a.png").write_text("mine")
    installed.release("1.0.1")
    installed.update()
    wait(lambda: installed.ask("/api/update").get("version") == "1.0.1")
    wait(lambda: installed.versions() == ["app-1.0.1", "app-pictures"])
    assert (mine / "a.png").is_file()
    assert (installed.root / "current.txt").read_text() == "app-1.0.1"
    assert installed.ask("/api/update")["error"] is None and (installed.home / "review.db").is_file()
    installed.launch("--quit")
    assert installed.ask("/api/app") == {} and not list(installed.home.glob("running-*"))
    assert installed.launch() == installed.url + "/"
    assert installed.ask("/api/app")["version"] == "1.0.1"


def test_two_users_of_one_folder(tmp_path, server):
    """A crash left bob a note with a port, and now alice's app answers there."""
    alice, bob = Installed(tmp_path, *server), Installed.__new__(Installed)
    bob.root, bob.home, bob.env = alice.root, tmp_path / "bob", {**alice.env, "CHESS_REVIEW_HOME": str(tmp_path / "bob")}
    with alice:
        bob.home.mkdir()
        note = next(alice.home.glob("running-*"))
        with bob:
            (bob_note,) = bob.home.glob("running-*")
            assert bob.url != alice.url
        bob_note.write_text(note.read_text())
        os.utime(bob_note, (0, 0))
        with bob:
            assert bob.url != alice.url
        assert alice.ask("/api/app")["version"] == "1.0.0"      # bob's --quit did not stop it


def test_another_program_takes_the_port_first(tmp_path, server, monkeypatch):
    """The app may not move on to the next port by itself: the launcher would wait at the wrong one."""
    i = Installed(tmp_path, *server)
    for k in ("CHESS_REVIEW_HOME", "CHESS_REVIEW_NO_BROWSER", "CHESS_REVIEW_START_S"):
        monkeypatch.setenv(k, i.env[k])
    monkeypatch.setenv("CHESS_REVIEW_DB", str(i.home / "review.db"))
    spec = importlib.util.spec_from_file_location("launch", i.root / "launch.py")
    launch = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launch)
    find, shown, taken = launch.free_port, [], int(server[1].rsplit(":", 1)[1])
    ports = iter([taken])
    monkeypatch.setattr(launch, "free_port", lambda: next(ports, None) or find())
    monkeypatch.setattr(launch, "show", shown.append)
    try:
        launch.start()
        assert len(shown) == 1 and shown[0].startswith("http") and str(taken) not in shown[0]
    finally:
        launch.stop()


def test_quit_during_an_update(installed):
    installed.release("1.0.1")
    installed.update()
    wait(lambda: (installed.root / "next.txt").exists())
    installed.launch("--quit")
    time.sleep(1)
    assert installed.ask("/api/app") == {} and not list(installed.home.glob("running-*"))
    installed.url = installed.launch().rstrip("/")      # and it still starts
    assert installed.ask("/api/app")["version"] in ("1.0.0", "1.0.1")


def test_a_version_that_does_not_start_is_undone(installed):
    installed.release("1.0.2", broken=True)
    installed.update()
    r = wait(lambda: (u := installed.ask("/api/update")).get("error") and u)
    assert r["version"] == "1.0.0" and "1.0.2 did not start" in r["error"] and "safe" in r["error"]
    assert installed.versions() == ["app-1.0.0"] and (installed.root / "current.txt").read_text() == "app-1.0.0"


@pytest.mark.parametrize("how", ["wrong_sum", "cut"])
def test_a_bad_download_changes_nothing(installed, how):
    installed.release("1.0.3", **{how: True})
    installed.update()
    r = wait(lambda: (u := installed.ask("/api/update")).get("error") and u)
    assert "not the expected one" in r["error"] and r["version"] == "1.0.0" and not r["installing"]
    assert installed.versions() == ["app-1.0.0"] and not (installed.root / "next.txt").exists()


def test_an_app_that_cannot_start_says_so(tmp_path, server):
    i = Installed(tmp_path, *server)
    (i.root / "app-1.0.0" / "chessreview" / "web.py").write_text("raise RuntimeError('broken on purpose')")
    shown = i.launch()
    assert shown.endswith("problem.html") and "broken on purpose" in (i.home / "problem.html").read_text()


# ---- what the installers and the release depend on

def test_installers_and_release_agree():
    unix = (ROOT / "install.sh").read_text(encoding="utf-8")
    windows = (ROOT / "install.ps1").read_text(encoding="utf-8")
    build = (ROOT / "packaging" / "build.py").read_text(encoding="utf-8")
    assert "ChessReview-app" in unix and "ChessReview-windows" in windows
    assert '"ChessReview-app.zip"' in build and '"ChessReview-windows.zip"' in build
    assert (ROOT / "pyproject.toml").read_text(encoding="utf-8").count(f'version = "{__version__}"') == 1


pwsh = shutil.which("pwsh") or shutil.which("powershell")


@pytest.mark.skipif(not pwsh, reason="no PowerShell")
def test_uninstall_leaves_the_folder_of_a_zip_alone(tmp_path):
    """Unpacked straight into Downloads, that folder holds other things too."""
    downloads = tmp_path / "Downloads"
    downloads.mkdir()
    for f in ("installed.json", "launch.py", "thesis.doc"):
        (downloads / f).write_text("{}")
    shutil.copy(ROOT / "packaging" / "uninstall.ps1", downloads)
    env = {**os.environ, "LOCALAPPDATA": str(tmp_path / "local"), "USERPROFILE": str(tmp_path), "TEMP": str(tmp_path)}
    r = subprocess.run([pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(downloads / "uninstall.ps1"), "-Quiet"],
                       env=env, capture_output=True, text=True, timeout=60)
    assert "delete its files yourself" in r.stdout and (downloads / "thesis.doc").is_file()


def test_setup_has_no_folder_name_inside_powershell_quotes():
    """An apostrophe in the user's name (O'Brien) would end the text."""
    assert "'%~dp0" not in (ROOT / "setup.bat").read_text() and "'%" not in (ROOT / "start.bat").read_text()


def test_update_bat_closes_the_app_behind_a_proxy(monkeypatch):
    spec = importlib.util.spec_from_file_location("update_source", ROOT / "packaging" / "update_source.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    asked = []

    class App(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append((self.command, self.path))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"app": "chess-review", "id": null}')
        do_POST = do_GET

        def log_message(self, *a):
            pass
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), App)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.setattr(module.time, "sleep", lambda s: None)
    module.stop_app(s.server_port)
    s.shutdown()
    assert asked == [("GET", "/api/app"), ("POST", "/api/quit")]
