"""Starts an installed Chess Review, opens it in the browser, and switches to a new version after an update.

    launch.py            start it (or only open the browser when it already runs)
    launch.py --quit     stop it
    launch.py --engine   download Stockfish if there is none (for install.sh)
    launch.py --cli ...  a command of the app itself, such as --cli import-pgn games.pgn

The folder this file is in:
    app-1.0.0/     one version of the app, with the Python packages it needs in lib/
    current.txt    the name of the version to start
    next.txt       written by an update (chessreview/update.py): the version to try next
    engine/        Stockfish (Windows; elsewhere it is downloaded to ~/.chess-review/engine)
    python/        Python itself
Games and settings are in ~/.chess-review, never here. This file uses only Python's standard library and stays as it
is when the app updates itself, so it can always go back to the version that worked.
"""
import glob
import hashlib
import html
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("CHESS_REVIEW_HOME") or Path.home() / ".chess-review")
if os.environ.get("CHESS_REVIEW_HOME"):
    os.environ.setdefault("CHESS_REVIEW_DB", str(DATA / "review.db"))
ID = hashlib.sha256(f"{ROOT}|{DATA}".encode()).hexdigest()[:16]     # two users may share one folder with the app
RUNNING = DATA / f"running-{ID}.json"
LOG = DATA / "app.log"
WINDOWS, MAC = sys.platform == "win32", sys.platform == "darwin"
FIRST_PORT = 5050 if MAC else 5000      # macOS uses 5000 for AirPlay
RESTART = 75
START_S = int(os.environ.get("CHESS_REVIEW_START_S", 120))   # a slow computer reads all files for the first time
NO_WINDOW = 0x08000000 if WINDOWS else 0
CERTIFICATES = ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/ca-bundle.pem",
                "/etc/ssl/cert.pem")


# ---- is it running, and where

def ask(port, path="/api/app", post=False, timeout=3):
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=b"{}" if post else None,
                                     headers={"X-Chess-Review": "1", "Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # never through a proxy
    try:
        with opener.open(request, timeout=timeout) as r:
            return r.read()
    except (OSError, ValueError, http.client.HTTPException):    # not there, or it stops in the middle of its answer
        return None


def version_at(port):
    """The version of our own app that answers on this port, or None."""
    try:
        answer = json.loads(ask(port) or b"{}")
        return answer.get("version") if answer.get("id") == ID else None
    except (ValueError, AttributeError):
        return None


def running():
    """What start() wrote: the port, and a mark that tells one start from the next."""
    try:
        r = json.loads(RUNNING.read_text(encoding="utf-8"))
        return int(r["port"]), r["mark"]
    except (OSError, ValueError, KeyError, TypeError):
        return None, None


def forget(mark):
    if running()[1] == mark:
        RUNNING.unlink(missing_ok=True)


def free_port():
    for port in range(FIRST_PORT, FIRST_PORT + 50):
        with socket.socket() as s:
            if not WINDOWS:     # there this would find a port free that is in use
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)     # one we just closed is free
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                pass
    raise RuntimeError("No free port found")


# ---- what the user sees

def show(url):
    print(url, flush=True)
    if os.environ.get("CHESS_REVIEW_NO_BROWSER") == "1":
        return
    if WINDOWS:
        os.startfile(url)
    elif MAC:
        subprocess.run(["open", url])
    else:
        webbrowser.open(url)


def problem():
    """There is no window to show an error in, so the browser shows it."""
    try:
        log = LOG.read_text(encoding="utf-8", errors="replace")[-6000:]
    except OSError:
        log = "(no log)"
    page = DATA / "problem.html"
    page.write_text(f"""<!doctype html><meta charset="utf-8"><title>Chess Review did not start</title>
<body style="font:16px/1.5 system-ui;max-width:44rem;margin:3rem auto;padding:0 1rem">
<h1>Chess Review did not start</h1>
<p>Restart your computer and open Chess Review again. If that does not help, install it again: your games are kept.</p>
<p>Still stuck? Copy the text below when you ask for help.</p>
<pre style="white-space:pre-wrap;background:#eee;color:#111;padding:1rem">{html.escape(log)}</pre>""", encoding="utf-8")
    show(page.as_uri())


# ---- starting

def python(windowless=False):
    here = Path(sys.executable).with_name("Chess Review.exe" if windowless else "python.exe")
    return str(here) if WINDOWS and here.is_file() else sys.executable


def start():
    DATA.mkdir(parents=True, exist_ok=True)
    port, mark = running()
    if port and version_at(port):
        return show(f"http://127.0.0.1:{port}/")
    if port and time.time() - RUNNING.stat().st_mtime < START_S:    # someone clicked twice: it is still starting
        for _ in range(30):
            if version_at(port):
                return show(f"http://127.0.0.1:{port}/")
            if running()[1] != mark:
                break
            time.sleep(1)
    for _ in range(3):
        port = free_port()
        up = launch(port)
        if up:
            return show(f"http://127.0.0.1:{port}/")
        if up is None or free_port() == port:     # else another program took it just before us: once more, on the next one
            break
    problem()
    sys.exit(1)


def launch(port):
    """Start the app on this port and wait until it answers. False when it stopped, None when it takes too long."""
    mark = str(time.time_ns())
    RUNNING.write_text(json.dumps({"port": port, "mark": mark}), encoding="utf-8")
    how = {"creationflags": 0x00000008 | 0x00000200} if WINDOWS else {"start_new_session": True}  # its own process
    keeper = subprocess.Popen([python(windowless=True), "-I", str(ROOT / "launch.py"), "--keep", str(port), mark],
                              cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, **how)
    for _ in range(START_S * 4):
        if version_at(port):
            return True
        if keeper.poll() is not None:
            return False
        time.sleep(0.25)
    return None


def stop():
    port, mark = running()
    if not port:
        return
    asked = 0
    for _ in range(120):        # keep() removes the file when everything has ended
        # no answer: it is just starting, or a crash left the file behind. Still there after a while: it was in the
        # middle of an update and the new version came up, so ask that one too
        if time.time() - asked > 2 and version_at(port) and ask(port, "/api/quit", post=True) is not None:
            asked = time.time()
        if running()[1] != mark:
            return
        time.sleep(0.25)
    forget(mark)


# ---- the process that stays: it runs the app, and swaps versions

def read(name):
    try:
        text = (ROOT / name).read_text(encoding="utf-8").strip()
        return text if text.startswith("app-") and (ROOT / text / "chessreview").is_dir() else None
    except OSError:
        return None


def versions():
    """Only our own: someone may have unpacked the zip between other files, and have an app-something of their own."""
    return [p.name for p in ROOT.glob("app-*") if (p / "chessreview").is_dir()]


def current():
    return read("current.txt") or max(versions(),
                                      key=lambda n: [int(x) if x.isdigit() else 0 for x in n[4:].split(".")])


def spawn(name, port, log, error=None):
    env = {**os.environ, "CHESS_REVIEW_ROOT": str(ROOT), "CHESS_REVIEW_ID": ID}
    env.pop("CHESS_REVIEW_UPDATE_ERROR", None)
    if error:
        env["CHESS_REVIEW_UPDATE_ERROR"] = error
    # python.exe with a hidden console: Stockfish then uses that one instead of opening a black window for every game
    return subprocess.Popen([python(), "-I", "-u", "-X", "utf8", str(ROOT / "launch.py"), "--run", name, str(port)],
                            cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, creationflags=NO_WINDOW)


def works(child, name, port):
    for _ in range(START_S * 4):
        if child.poll() is not None:
            return False
        if version_at(port) == name[4:]:
            return ask(port, "/", timeout=30) is not None
        time.sleep(0.25)
    return False


def write(name, text):
    tmp = ROOT / (name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, ROOT / name)


def keep(port, mark):
    try:
        os.replace(LOG, LOG.with_suffix(".old.log"))    # this run and the one before
    except OSError:
        pass
    with open(LOG, "ab") as log:
        name = current()
        child = spawn(name, port, log)
        while child.wait() == RESTART:
            new = read("next.txt")
            (ROOT / "next.txt").unlink(missing_ok=True)
            if not new or new == name:
                child = spawn(name, port, log)
                continue
            child = spawn(new, port, log)
            if works(child, new, port):
                write("current.txt", new)
                name = new
                for old in versions():
                    if old != name:
                        shutil.rmtree(ROOT / old, ignore_errors=True)
            elif child.poll() == 0:     # stopped by the user in the meantime
                break
            else:
                child.kill()
                child.wait()
                shutil.rmtree(ROOT / new, ignore_errors=True)
                child = spawn(name, port, log, f"Version {new[4:]} did not start on this computer, so you are back on "
                                               f"{name[4:]}. Your games are safe.")
    forget(mark)


def command(name, args):
    use(name)
    sys.argv[0] = "chess-review"
    from chessreview.cli import main
    main(args)


def use(name):
    """Make this version of the app importable."""
    sys.path[:0] = [str(ROOT / name), str(ROOT / name / "lib")]
    import ssl
    paths = ssl.get_default_verify_paths()
    if not WINDOWS and not (paths.cafile or "SSL_CERT_FILE" in os.environ):
        for f in CERTIFICATES:      # this Python was built elsewhere: show it where this system keeps them
            if os.path.isfile(f):
                os.environ["SSL_CERT_FILE"] = f
                break


def main(args):
    if args[:1] == ["--quit"]:
        stop()
    elif args[:1] == ["--keep"]:
        keep(int(args[1]), args[2])
    elif args[:1] == ["--run"]:
        command(args[1], ["serve", "--port", args[2]])
    elif args[:1] == ["--cli"]:
        command(current(), args[1:])
    elif args[:1] == ["--engine"]:
        use(current())
        from chessreview import getengine
        sys.exit(getengine.main(["--if-missing"]))
    else:
        start()


if __name__ == "__main__":
    main(sys.argv[1:])
