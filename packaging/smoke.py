"""Uses a running, installed Chess Review for a minute (ci.yml): python packaging/smoke.py HOME [--engine] [--update VERSION]

HOME: its data folder, which says on which port it runs. --engine: also analyse a game. --update: install the update that
is waiting and see that this version runs. Uses only the standard library."""
import http.client
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

running = next(Path(sys.argv[1]).glob("running-*.json"))
url = f"http://127.0.0.1:{json.loads(running.read_text())['port']}"


def ask(path, post=None):
    request = urllib.request.Request(url + path, data=None if post is None else json.dumps(post).encode(),
                                     headers={"X-Chess-Review": "1", "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=60) as r:
        return r.read()


for path in ("/", "/openings", "/games", "/practice", "/progress", "/api/setup", "/api/update", "/api/courses"):
    try:
        print(path, len(ask(path)), "bytes")
    except urllib.error.HTTPError as e:
        if path != "/api/setup" or e.code != 404:       # /api/setup is newer than the rest
            raise
        print(path, e.code)

if "--engine" in sys.argv:
    game = json.loads(ask("/api/games"))
    game = (game["games"] if isinstance(game, dict) else game)[-1]
    ask(f"/api/game/{game['id']}/analyze", {"depth": 8})
    end = time.time() + 240
    while time.time() < end:
        status = json.loads(ask(f"/api/game/{game['id']}/status"))
        if status.get("state") in ("done", "error"):
            break
        time.sleep(1)
    print("analysis:", status)
    assert status["state"] == "done", status
    review = json.loads(ask(f"/api/game/{game['id']}"))["review"]
    print("engine:", review["engine"], "moves:", len(review["plies"]))
    assert "Stockfish" in review["engine"] and review["plies"]
if "--update" in sys.argv:
    version = sys.argv[sys.argv.index("--update") + 1]
    print("update:", json.loads(ask("/api/update/install", {})))
    end, now = time.time() + 120, {}
    while now.get("version") != version:
        assert time.time() < end and not now.get("error"), now
        time.sleep(1)
        try:
            now = json.loads(ask("/api/update"))
        except (OSError, http.client.HTTPException):    # it is restarting
            now = {}
    print("updated to", now["version"])
print("OK")
