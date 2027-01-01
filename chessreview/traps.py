"""Opening traps: natural moves that lose, for every opening and both colours, from the safest to the riskiest.

A collection ("pack") is two files in chessreview/traps/: <id>.json and <id>.pgn, one game per trap, in the format of a course
(course.py). The app reads a pack like a course, so its lines can be studied and drilled with the same pages.

    <id>.json   opening   name of the opening
                color     who sets the traps
                courses   the opening courses whose page shows them
                order     place among the openings
                start     the moves they share (`starts` when there are several ways in)
                intro     a few sentences: what to look out for in this opening
                also      traps that a course already teaches, as "<course>/<line>": listed here, not written twice

What a trap is worth is computed, never written by hand:
- slip   the opponent's mistake: the move that costs them most (the first of them, if several cost a lot)
- worst  the score you are left with if the opponent never goes wrong: the lowest score after any move of yours up to the slip.
         The list is sorted by it.
- gain   what you have at the end of the line, in words: mate, the queen, a piece ...
- win    the score after the slip; falls: how many players fall for it, of those who had the position in real games
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

DIR = Path(__file__).parent / "traps"
CAP = 6.0        # beyond this many pawns ahead nothing more is won, so that a mate at the end doesn't hide the real mistake
AHEAD = 0.8      # the mistake leaves you at least this far ahead
RISKS = [        # from the lowest score against perfect play
    {"id": "safe", "from": -0.5, "name": "Safe", "text": "Even the best answer leaves you with a normal game."},
    {"id": "small", "from": -1.2, "name": "Small risk", "text": "The best answer leaves you a little worse, about a pawn."},
    {"id": "risky", "from": -2.5, "name": "Risky", "text": "If they find the best answer, you are clearly worse."},
    {"id": "gamble", "from": -999, "name": "Gamble", "text": "It works or you are lost. For fast games and for fun."},
]
VALUES = {"p": 1, "n": 3, "b": 3, "r": 5, "q": 9}
FEW = 20         # with fewer games than this we don't say how many fall for it; nor if more games reach the end another way


def packs() -> dict[str, dict]:
    out = {}
    for f in DIR.glob("*.json"):
        if "." in f.stem or not f.with_suffix(".pgn").exists():     # <id>.evals.json, <id>.freq.json; or a pack without its lines
            continue
        m = json.loads(f.read_text(encoding="utf-8"))
        start = m["start"]
        out[f.stem] = {**m, "file": f"{f.stem}.pgn", "group": "traps", "title": f"{m['opening']}: traps for {m['color'].title()}",
                       "basics": {}, "plans": {"main": {"title": "Traps", "move": start, "choice": None, "map": "", "tips": {}}},
                       "chapters": [{"id": "traps", "title": "Traps", "moves": start, "intro": " ".join(m["intro"])}]}
    return dict(sorted(out.items(), key=lambda kv: (kv[1]["order"], kv[1]["color"] != "white")))


def _view(ev: Optional[dict], white: bool) -> Optional[float]:
    """The score for the side that sets the trap, in pawns, at most CAP."""
    if not ev:
        return None
    v = (99.0 if ev["mate"] > 0 else -99.0) if ev.get("mate") is not None else ev["cp"] / 100
    return max(-CAP, min(CAP, v if white else -v))


def _count(fen: str, white: bool) -> dict[str, int]:
    placed = fen.split()[0]
    return {p: placed.count(p.upper() if white else p) for p in VALUES}


def _gain(before: str, end: str, score: Optional[dict], white: bool) -> str:
    """What the trap wins, from the pieces before the mistake and at the end of the line. A trade can be half done at the
    end, so nothing is promised that Stockfish's score there doesn't bear out."""
    if score and (score.get("mate") is not None) and _view(score, white) > 0:
        return "forced mate"
    v = _view(score, white) or 0
    mine = {p: _count(before, white)[p] - n for p, n in _count(end, white).items()}
    theirs = {p: _count(before, not white)[p] - n for p, n in _count(end, not white).items()}
    net = sum(VALUES[p] * (theirs[p] - mine[p]) for p in VALUES)
    if theirs["q"] > mine["q"] and net >= 3 and v >= 3:
        return "wins the queen"
    if net >= 4.5 and v >= 3:
        return "wins a rook"
    if net >= 2.5 and v >= 2:
        return "wins a piece"
    if theirs["r"] > mine["r"] and net >= 1.5 and v >= 1.2:
        return "wins rook for minor piece"
    if 0.9 <= net < 2.5 and v < 3:
        return "wins a pawn" if net < 1.9 else "wins pawns"
    return "a winning position" if v >= 3 else "a clear advantage"


def rate(line: dict, evals: dict, freq: Optional[dict], white: bool) -> Optional[dict]:
    """What a trap is worth, from Stockfish's scores and real games. None if there is no mistake in it (or no scores yet)."""
    moves, slip, most = line["moves"], None, 0.0
    costs = []
    for i, m in enumerate(moves):
        a, b = _view(evals.get(m["key_before"]), white), _view(evals.get(m["key"]), white)
        if not m["mine"] and a is not None and b is not None:
            costs.append((i, b - a, b))
    for i, cost, left in [c for c in costs if c[2] >= AHEAD] or costs:      # a mistake that leaves the game level isn't the trap
        if cost > most + 0.2:
            slip, most = i, cost
    if slip is None:
        return None
    before = [(v, i) for i, m in enumerate(moves[:slip]) if m["mine"] and (v := _view(evals.get(m["key"]), white)) is not None]
    worst, at = min(before) if before else (_view(evals[moves[slip]["key_before"]], white), slip - 1)
    m, pos = moves[slip], (freq or {}).get("positions", {})
    games = pos.get(m["key_before"], 0)
    # the move itself where it was counted; the position after it is also reached by other move orders
    fell = (freq or {}).get("moves", {}).get(f"{m['key_before']} {m['san']}", pos.get(m["key"], 0))
    escape = moves[at + 1] if at + 1 < len(moves) else m        # where the opponent could have done best
    last = _view(evals.get(moves[-1]["key"]), white)
    return {"slip": slip, "san": m["san"], "loss": round(most, 1), "worst": round(worst, 2), "win": round(_view(evals[m["key"]], white), 2),
            "best": evals[m["key_before"]].get("best"), "best_score": round(_view(evals[m["key_before"]], white), 2),
            "escape": {"ply": at + 1, "number": escape["number"], "san": evals[escape["key_before"]].get("best")},
            "mate": moves[-1]["san"].endswith("#"), "end": last,
            "gain": "mate" if moves[-1]["san"].endswith("#") else _gain(moves[slip]["fen_before"], moves[-1]["fen"], evals.get(moves[-1]["key"]), white),
            "games": games, "falls": round(100 * fell / games) if games >= FEW and fell <= games else None,
            "risk": next(r["id"] for r in RISKS if worst >= r["from"])}


def _answers(course: dict) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for ln in course["lines"].values():
        for m in ln["moves"]:
            if m["mine"]:
                out.setdefault(m["key_before"], set()).add(m["san"])
    return out


def prepare(course: dict) -> None:
    """Rate the traps of a pack, find where the drill of each begins, and put the safest first."""
    white, answers = course["meta"]["color"] == "white", _answers(course)
    for ln in course["lines"].values():
        t = rate(ln, course["evals"], course["freq"], white)
        if not t:
            continue
        shared = [i for i, m in enumerate(ln["moves"]) if m["mine"] and len(answers[m["key_before"]]) > 1]
        first = shared[-1] + 2 if shared else 0         # from here on only this trap is possible
        lead = [i for i, m in enumerate(ln["moves"]) if m["mine"] and i < t["slip"]]
        last2 = lead[-2] if len(lead) > 1 else lead[0] if lead else 0       # the last two moves that set it
        # begin where only this trap is left, but never after the move that sets it (another trap's move there isn't a mistake: course.other_trap)
        t["from"] = min(max(first, last2), lead[-1]) if lead else first
        ln["trap"] = t
    course["order"].sort(key=lambda lid: safest(course["lines"][lid].get("trap")))
    course["chapters"][0]["lines"] = list(course["order"])


def risks() -> list[dict]:
    return [{k: r[k] for k in ("id", "name", "text")} for r in RISKS]


def safest(t: Optional[dict]) -> tuple:
    return (-t["worst"], -(t["falls"] or 0), -t["games"]) if t else (99, 0, 0)


def problems(course: dict) -> list[str]:
    """What is wrong with a pack (tools/check_traps.py and the tests)."""
    out, answers, seen, titles = [], _answers(course), {}, set()
    for lid, ln in course["lines"].items():
        t, moves = ln.get("trap"), ln["moves"]
        if not t:
            out.append(f"{lid}: no mistake of the opponent found")
            continue
        slip = moves[t["slip"]]
        if t["loss"] < 0.8 or t["win"] < AHEAD:
            out.append(f"{lid}: {slip['number']} {slip['san']} is no real mistake (costs {t['loss']}, leaves you at {t['win']:+})")
        if not moves[-1]["mine"]:
            out.append(f"{lid}: ends with a move of the opponent")
        if (t["end"] or 0) < 0.7:
            out.append(f"{lid}: ends with only {t['end']:+} for you")
        if len(moves) - t["slip"] < 2:
            out.append(f"{lid}: doesn't show how to punish the mistake")
        for m in moves[t["slip"]:]:
            if m["mine"] and len(answers[m["key_before"]]) > 1:
                out.append(f"{lid}: after the mistake two traps want different moves: {m['fen_before']} {sorted(answers[m['key_before']])}")
            if m["mine"] and (m["loss"] or 0) > 1.0 and (_view(m["eval"], course["meta"]["color"] == "white") or 0) < 2:
                out.append(f"{lid}: {m['number']} {m['san']} throws away {m['loss']} (best {m['best']})")
        twin = seen.setdefault((slip["key_before"], slip["san"]), lid)
        if twin != lid:
            out.append(f"{lid}: the same mistake as {twin}")
        if ln["title"] in titles:
            out.append(f"{lid}: title used twice")
        titles.add(ln["title"])
        if not ln["summary"]:
            out.append(f"{lid}: no summary")
        told = [moves[t["slip"] - 1], slip, moves[min(t["slip"] + 1, len(moves) - 1)]]
        if not all(m["comment"] for m in told):
            out.append(f"{lid}: needs notes on the move that sets the trap, the mistake and the punishment")
    return out


def listing(db) -> dict:
    """Every trap of every opening, the safest first."""
    from . import course as C, training
    prog, rows, openings = training.progress_map(db), [], {}
    for pid, meta in C.TRAPS.items():
        pack = C.load(pid)
        found = [(pid, lid, pack["lines"][lid].get("trap"), pack["lines"][lid]) for lid in pack["order"]]
        for ref in meta.get("also", []):
            cid, lid = ref.split("/")
            c = C.load(cid)
            found.append((cid, lid, rate(c["lines"][lid], c["evals"], c["freq"], c["me"]), c["lines"][lid]))
        n = 0
        for cid, lid, t, ln in found:
            if not t:
                continue
            n += 1
            shown = ln["moves"][t["slip"]]
            rows.append({"book": cid, "id": lid, "pack": pid, "color": meta["color"], "opening": meta["opening"], "title": ln["title"],
                         "text": C.move_text(ln["moves"][:t["slip"] + 1]), "summary": ln["summary"], "fen": shown["fen"], "last": shown["uci"],
                         "status": C.line_status(prog.get(C.item_id(cid, lid))), "drill": ln["drill"], **t})
        openings[pid] = {"id": pid, "opening": meta["opening"], "color": meta["color"], "courses": [{"id": c, "title": C.COURSES[c]["title"]} for c in meta["courses"]], "start": meta["start"],
                         "intro": meta["intro"], "traps": n}
    rows.sort(key=safest)
    return {"traps": rows, "packs": list(openings.values()), "risks": risks()}
