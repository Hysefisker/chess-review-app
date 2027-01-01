"""How much of an opening to learn: the lines you need most, a solid repertoire, or everything.

Nobody marks lines as important by hand. For every position of a course we know how often it comes up in real games
(freq.json) and what Stockfish thinks of it (evals.json), so the choice is computed:

1. `reach()`: how likely you are to stand in each position if you play the course moves yourself. At the opponent's
   moves the chances follow the real games; at your own moves the course move is certain.
2. A line is worth the chances of all its positions where you must find a move, more so when the opponent just made
   a mistake that has to be punished.
3. Lines are picked one by one, each time the one that adds most to what is already picked. So of two similar lines
   only the better one is chosen, and the other one says which line replaces it.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Optional

import chess

LEVELS = [
    {"id": 1, "name": "Must know", "text": "The few lines you need most. Start here."},
    {"id": 2, "name": "Solid", "text": "Adds the replies you meet now and then."},
    {"id": 3, "name": "Everything", "text": "Every line of the course, also the rare ones."},
]
SIZE = {1: (8, 12), 2: (20, 36)}   # at least and at most this many lines
WORTH = {1: 0.10, 2: 0.015}         # stop when the next line adds less than this (1 = one move in every game)
TRICKS = 3                         # of the first chapter: the idea, and at most this many tricks at level 1
READY = 4                          # "you know your answer at move 4 in x% of games"
SMOOTH = 4                         # rare positions: a handful of games says little about the next move
OTHER_WAY = 0.35                   # a plan with its own choice of move (a trick, another variation) next to the main one
PUNISH = 2.0                       # extra weight of a move that punishes a mistake


def _group(course: dict, line: dict) -> str:
    return line["plan"] if course["meta"]["plans"][line["plan"]]["choice"] is not None else "main"


def reach(course: dict, group: str) -> dict[str, float]:
    """Chance of each position (key), of the games that reach the course, when you play the lines of this group."""
    from .course import start_keys
    freq = (course["freq"] or {}).get("positions", {})
    lines = [ln for ln in course["lines"].values() if ln["drill"] and _group(course, ln) == group]
    starts = {k for k, _ in start_keys(course)}
    kids: dict[str, dict[str, bool]] = defaultdict(dict)   # position -> next positions; True when the move is yours
    ply: dict[str, int] = {}
    roots = set()
    for ln in lines:
        first = next((i for i, m in enumerate(ln["moves"]) if m["key_before"] in starts), None)
        first = first if first is not None else 0
        roots.add(ln["moves"][first]["key_before"])
        for m in ln["moves"][first:]:
            kids[m["key_before"]][m["key"]] = m["mine"]
            ply[m["key_before"]] = max(ply.get(m["key_before"], 0), m["ply"])
            ply[m["key"]] = max(ply.get(m["key"], 0), m["ply"] + 1)
    p: dict[str, float] = defaultdict(float)
    inner = {k for v in kids.values() for k in v}
    roots = {r for r in roots if r not in inner} or roots
    total = sum(freq.get(r, 0) + 1 for r in roots)
    for r in roots:
        p[r] += (freq.get(r, 0) + 1) / total
    for k in sorted(kids, key=lambda k: ply[k]):
        nxt = kids[k]
        if any(nxt.values()):           # your move: certain (two answers to the same position share it)
            for c in nxt:
                p[c] += p[k] / len(nxt)
        else:
            here = max(freq.get(k, 0), sum(freq.get(c, 0) for c in nxt))
            for c in nxt:
                p[c] += p[k] * (freq.get(c, 0) + SMOOTH / (len(nxt) + 1)) / (here + SMOOTH)
    return dict(p)


def _tasks(course: dict, line: dict, p: dict[str, float]) -> dict[str, float]:
    """The positions of a line where you have to find a move, with what each is worth."""
    out, prev = {}, None
    choice = course["meta"]["plans"][line["plan"]]["choice"]
    for i, m in enumerate(line["moves"]):
        if m["mine"] and i > (choice if choice is not None else -1):
            bonus = PUNISH if prev and (prev.get("loss") or 0) >= 1.2 and "?" in prev["nags"] else 0
            out[m["key_before"]] = p.get(m["key_before"], 0) * (1 + bonus)
        prev = m
    return out


def gain(line: dict, mine_white: bool) -> float:
    """How far ahead the line leaves you, in pawns (a queen won counts more than a pawn; a mate counts 10)."""
    ev = next((m["eval"] for m in reversed(line["moves"]) if m.get("eval")), None)
    if line["moves"][-1]["san"].endswith("#"):
        return 10.0 if line["moves"][-1]["mine"] else -10.0
    if not ev:
        return 0.0
    v = (10.0 if ev["mate"] > 0 else -10.0) if ev.get("mate") is not None else ev["cp"] / 100
    return max(-10.0, min(10.0, v if mine_white else -v))


def ready(course: dict, lines: set[str], p: dict[str, float], move: int = READY) -> float:
    """In how many of 100 games you still know your answer at move `move` with these lines."""
    keys = {m["key_before"] for lid in lines for m in course["lines"][lid]["moves"]
            if m["mine"] and m["number"] == move and course["lines"][lid]["drill"] and _group(course, course["lines"][lid]) == "main"}
    return 100 * sum(p.get(k, 0) for k in keys)


def ranking(course: dict) -> dict:
    """Level of every line, the reason it is there or not, and how well each level prepares you. Cached in the course."""
    if "levels" in course:
        return course["levels"]
    white = course["me"] == chess.WHITE
    groups = {_group(course, ln) for ln in course["lines"].values()}
    p = {g: reach(course, g) for g in groups}
    weight = {g: 1.0 if g == "main" else OTHER_WAY for g in groups}
    tasks = {lid: {(_group(course, ln), k): v * weight[_group(course, ln)] for k, v in _tasks(course, ln, p[_group(course, ln)]).items()}
             for lid, ln in course["lines"].items()}
    basics = course["chapters"][0]["lines"]
    lessons = [lid for lid in basics if not course["lines"][lid]["drill"]][:1]
    model = [] if lessons and basics[0] in lessons else basics[:1]
    # a trick is worth how often the opponent walks into it times what it wins
    value, often = {}, {}
    for lid in basics:
        ln = course["lines"][lid]
        if lid in lessons + model or not ln["drill"]:
            continue
        g = _group(course, ln)
        slip = next((i for i, m in reversed(list(enumerate(ln["moves"]))) if not m["mine"] and "?" in m["nags"]), len(ln["moves"]) - 2)
        often[lid] = p[g].get(ln["moves"][slip]["key"], 0)
        value[lid] = often[lid] * max(0.5, gain(ln, white)) * (1.0 if g == "main" else 0.8)
    tricks = sorted(value, key=lambda lid: -value[lid])
    level: dict[str, int] = {lid: 1 for lid in lessons + model + tricks[:TRICKS]}
    known: set = set()
    for lid in level:
        known |= set(tasks[lid])
    order = list(level)
    added = {}
    rest = [lid for lid, ln in course["lines"].items() if lid not in level and ln["drill"]]
    for lv in (1, 2):
        least, most = SIZE[lv]
        while rest:
            best = max(rest, key=lambda lid: sum(v for t, v in tasks[lid].items() if t not in known))
            new = sum(v for t, v in tasks[best].items() if t not in known)
            if len(order) >= most or (len(order) >= least and new < WORTH[lv]):
                break
            level[best], added[best] = lv, new
            order.append(best)
            rest.remove(best)
            known |= set(tasks[best])
    # what is left, in the order it would be added next
    left = sorted(rest, key=lambda lid: -sum(v for t, v in tasks[lid].items() if t not in known))
    order += left + [lid for lid in course["order"] if lid not in level and lid not in left]
    for lid in order:
        level.setdefault(lid, 3)
    course["levels"] = {"level": level, "order": order, "value": value, "often": often, "worth": tasks, "reach": p,
                        "ready": {lv: ready(course, {lid for lid, v in level.items() if v <= lv}, p["main"]) for lv in (1, 2, 3)}}
    return course["levels"]


def lines_at(course: dict, level: Optional[int], started: set[str] = frozenset()) -> set[str]:
    """The lines you learn at a level. Lines you have already begun stay, whatever the level. None means everything."""
    if level not in (1, 2) or course["meta"]["group"] == "traps":   # traps have no levels
        return set(course["lines"])
    lv = ranking(course)["level"]
    return {lid for lid, v in lv.items() if v <= level or lid in started}


def instead(course: dict, lid: str, level: int) -> Optional[dict]:
    """For a line left out at this level: the line you do learn that is most like it. For two tricks also how many
    times as often you get to play the one that was kept."""
    r = ranking(course)
    if r["level"][lid] <= level:
        return None
    line = course["lines"][lid]
    path = [m["uci"] for m in line["moves"]]

    def same(other: str) -> int:
        n = 0
        for a, b in zip(path, course["lines"][other]["moves"]):
            if a != b["uci"]:
                break
            n += 1
        return n
    kept = [x for x in r["order"] if r["level"][x] <= level and course["lines"][x]["drill"]]
    tricks = [x for x in kept if x in r["often"]] if lid in r["often"] else []
    best = max(tricks or kept, key=lambda x: (same(x), course["lines"][x]["plan"] == line["plan"]))
    times = None
    if tricks and r["often"][lid] > 0:
        times = round(r["often"][best] / r["often"][lid], 1)
    from .course import start_keys
    close = same(best) > min(ply for _, ply in start_keys(course))   # they share more than the first moves of the course
    return {"id": best, "title": course["lines"][best]["title"], "close": close, "times": times if times and times >= 1.5 else None}


def choices(course: dict) -> list[dict]:
    """The levels for the page: how many lines each has and how well it prepares you."""
    r = ranking(course)
    return [{**lv, "lines": sum(v <= lv["id"] and course["lines"][lid]["drill"] for lid, v in r["level"].items()),
             "ready": round(r["ready"][lv["id"]]), "move": READY} for lv in LEVELS]
