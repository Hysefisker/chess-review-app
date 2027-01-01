"""Opening traps: every collection is sound, the list is sorted by risk, and traps are drilled like opening lines."""
import re
from pathlib import Path

import chess
import pytest

from chessreview import course as C, traps as T
from chessreview.db import DB
from chessreview.web import create_app


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    return DB(str(tmp_path_factory.mktemp("traps") / "x.db"))


@pytest.fixture(scope="module")
def client(db):
    return create_app(db).test_client()


@pytest.fixture(scope="module")
def listing(client):
    r = client.get("/api/traps")
    assert r.status_code == 200
    return r.get_json()


@pytest.mark.parametrize("pid", list(C.TRAPS))
def test_every_pack_is_sound(pid):
    meta = C.TRAPS[pid]
    pack = C.load(pid)
    assert pack["lines"] and T.problems(pack) == []
    assert meta["color"] in ("white", "black") and set(meta["courses"]) <= set(C.COURSES)
    for ref in meta.get("also", []):    # traps a course teaches already
        cid, lid = ref.split("/")
        c = C.load(cid)
        assert c["me"] == pack["me"], ref
        assert T.rate(c["lines"][lid], c["evals"], c["freq"], c["me"]), ref


def test_the_list_has_every_trap_and_starts_with_the_safest(listing):
    rows = listing["traps"]
    assert len(rows) == sum(len(C.load(p)["lines"]) + len(m.get("also", [])) for p, m in C.TRAPS.items()) == sum(p["traps"] for p in listing["packs"])
    assert [t["worst"] for t in rows] == sorted((t["worst"] for t in rows), reverse=True)
    names = [r["id"] for r in listing["risks"]]
    assert [names.index(t["risk"]) for t in rows] == sorted(names.index(t["risk"]) for t in rows)


def test_a_row_shows_the_position_after_the_mistake(listing):
    for t in listing["traps"]:
        assert t["book"] in C.BOOKS and t["pack"] in C.TRAPS
        assert chess.Board(t["fen"]).turn == (t["color"] == "white"), t["id"]
        assert t["text"].split(".")[-1].endswith(t["san"]), t["id"]
        assert t["gain"] and (0 <= t["falls"] <= 100 if t["falls"] is not None else True), t["id"]


def test_what_a_trap_wins():
    start, view = chess.STARTING_FEN, lambda cp: {"cp": cp, "mate": None}
    no = lambda sq: (lambda b: (b.remove_piece_at(sq), b.fen())[1])(chess.Board())  # noqa: E731
    assert T._gain(start, no(chess.D8), view(900), True) == "wins the queen"
    assert T._gain(start, no(chess.D1), view(-900), False) == "wins the queen"
    assert T._gain(start, no(chess.B8), view(280), True) == "wins a piece"
    assert T._gain(start, no(chess.B8), view(110), True) == "a clear advantage"      # it is taken back next move
    assert T._gain(start, start, {"cp": None, "mate": -3}, False) == "forced mate"
    assert T._gain(start, start, view(400), True) == "a winning position"


def test_a_trap_is_read_and_drilled_like_a_line(client, db):
    pid = next(iter(C.TRAPS))
    first = C.load(pid)["order"][0]
    assert client.get(f"/api/course/{pid}/next").get_json() == {"line": first}
    ln = client.get(f"/api/course/{pid}/line/{first}").get_json()
    assert ln["drill_start"] == ln["trap"]["from"] < ln["trap"]["slip"]
    assert ln["moves"][ln["drill_start"]]["mine"] and not ln["moves"][ln["trap"]["slip"]]["mine"]
    assert client.get(f"/api/course/{pid}").get_json()["risks"][0]["id"] == "safe"
    assert client.post(f"/api/course/{pid}/result", json={"line": first, "ok": False}).status_code == 200
    db_row = next(t for t in client.get("/api/traps").get_json()["traps"] if (t["book"], t["id"]) == (pid, first))
    assert db_row["status"] == "learning"
    assert client.get(f"/api/course/{pid}/next?exclude={first}").get_json()["line"] != first
    assert client.post(f"/api/course/{pid}/result", json={"line": "nothing", "ok": True}).status_code == 404


def test_the_drill_starts_before_the_mistake():
    for pid in C.TRAPS:
        pack = C.load(pid)
        for ln in pack["lines"].values():
            if "trap" not in ln:
                continue        # reported by test_every_pack_is_sound
            at, slip = ln["trap"]["from"], ln["trap"]["slip"]
            assert at < slip and ln["moves"][at]["mine"], (pid, ln["id"])
            for i, m in enumerate(ln["moves"][at:], at):        # where another trap plays something else, the app knows its name
                for san in pack["nodes"][m["key_before"]]["moves"] if m["mine"] else []:
                    assert san == m["san"] or (i < slip and C.other_trap(pid, ln, i, san)), (pid, ln["id"], san)


@pytest.mark.parametrize("path", ["/traps", "/openings", "/openings/ruy-lopez", *[f"/openings/{p}" for p in list(C.TRAPS)[:1]]])
def test_pages_have_no_inline_scripts(client, path):
    page = client.get(path)
    html = page.get_data(as_text=True)
    assert page.status_code == 200 and not re.search(r"<script(?![^>]*src=)|\son\w+=", html)
    static = Path(C.__file__).parent / "static"
    for name in re.findall(r'(?:src|href)="/static/([^"]+)"', html):
        assert (static / name).is_file(), name
    assert "traps.js" in html and "traps.css" in html
    assert re.search(r'href="/openings" class="on"', html)


def test_a_due_trap_comes_back_in_practice(tmp_path):
    db = DB(str(tmp_path / "due.db"))
    pid = next(iter(C.TRAPS))
    lid = C.load(pid)["order"][0]
    C.record(db, pid, lid, True, now=1_700_000_000)
    queue = create_app(db).test_client().get("/api/practice/queue").get_json()["queue"]
    assert (pid, lid) in [(x.get("course"), x.get("line")) for x in queue]
