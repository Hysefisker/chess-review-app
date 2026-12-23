"""Today: one position from your last games, and one plan that exercises and opening lines share."""
from __future__ import annotations

import time
from datetime import datetime
from typing import Callable, Optional

from . import course, story, training

RECENT = 10          # look for the moment to fix in your last analysed games
DRILLS = 5           # exercises of the theme that costs you most
MAX_REPEAT = 3       # opening lines to repeat in one day's plan


def midnight(now: Optional[int] = None) -> int:
    day = datetime.fromtimestamp(now or int(time.time())).date()
    return int(datetime.combine(day, datetime.min.time()).timestamp())


def _moments(bank: dict, games: list[dict], tales: dict) -> list[tuple[dict, dict, dict]]:
    """(exercise, game, turning point) from your last games, best first: newest game, costliest move."""
    by_ply: dict[tuple, dict] = {}
    for it in bank["items"].values():
        if it.get("mine") and it["kind"] in ("tactic", "safety") and not it.get("solved_in_game"):
            k = (it["game_id"], it["ply"])
            if k not in by_ply or it["kind"] == "tactic":   # something to win beats something to avoid
                by_ply[k] = it
    out = []
    for g in games:
        mine = [it for (gid, _), it in by_ply.items() if gid == g["id"]]
        main = (tales[g["id"]].get("point") or {}).get("index")
        mine.sort(key=lambda it: (it["ply"] - 1 != main, -(it["win"] - it["win_after"])))
        out += [(it, g, tales[g["id"]].get("point") if it["ply"] - 1 == main else None) for it in mine]
    return out


def _opening_steps(db, prog: dict, now: int, order: Optional[str], level: Optional[int] = None) -> list[dict]:
    """However many openings you learn: a few lines to repeat (from all of them, longest due first) and one new line,
    from the opening you drilled last while it has new lines, then from the next one in the list."""
    days = {cid: course.today(db, course.load(cid), prog, now, order, level) for cid in course.COURSES}
    due = sorted((p["due"], *k.split(":", 2)[1:]) for k, p in prog.items() if k.startswith("course:") and p["due"] <= now)
    known = [(cid, lid) for _, cid, lid in due
             if cid in course.COURSES and lid in (ls := course.load(cid)["lines"]) and ls[lid]["drill"]]
    title = lambda cid, lid: course.load(cid)["lines"][lid]["title"]  # noqa: E731
    drilled = [(cid, lid) for cid, t in days.items() for lid in t["drilled"]]
    new_done = sum(t["new_done"] for t in days.values())
    steps = []
    if known:
        todo = known[:MAX_REPEAT]
        steps.append({"kind": "repeat", "title": "Repeat your opening lines", "text": ", ".join(title(*x) for x in todo),
                      "amount": f"{len(todo)} line{'s' if len(todo) != 1 else ''}", "href": "/practice#repeat", "done": False,
                      "queue": [{"type": "drill", "course": cid, "line": lid, "title": title(cid, lid)} for cid, lid in todo]})
    elif len(drilled) > new_done:
        steps.append({"kind": "repeat", "title": "Repeat your opening lines", "text": "All lines that were due",
                      "amount": f"{len(drilled) - new_done} done", "href": "/openings", "done": True, "queue": []})
    if new_done:
        first = next((x for x in drilled if x[1] in days[x[0]]["learned"]), None)
        steps.append({"kind": "learn", "title": "Learn a new line", "text": title(*first) if first else "",
                      "amount": f"{new_done} done", "href": f"/openings/{first[0]}" if first else "/openings", "done": True, "queue": []})
        return steps
    recent = course.last_course(db)
    cid = next((c for c in ([recent] if recent else []) + list(days) if days[c]["new"]), None)
    if cid:
        n = days[cid]["new"][0]
        steps.append({"kind": "learn", "title": f"Learn: {n['title']}", "text": f"{course.COURSES[cid]['title']}, a new line", "amount": "1 line",
                      "href": f"/openings/{cid}#line={n['id']}", "done": False,
                      "queue": [{"type": "learn", "course": cid, "line": n["id"], "title": n["title"]}]})
    return steps


def _state(db, bank: dict, agg: Optional[dict], order: Optional[str], now: Optional[int] = None,
           level: Optional[int] = None) -> dict:
    now = now or int(time.time())
    since = midnight(now)
    prog = training.progress_map(db)
    all_games = db.list_games()
    games = [g for g in all_games if g["reviewed"] and g["user_color"]][:RECENT]
    tales = story.stories(db, [g["id"] for g in games])
    moments = _moments(bank, games, tales)
    ids = {it["id"] for it, _, _ in moments}
    done = {i for i, p in prog.items() if (p["last"] or 0) >= since}
    fresh = [m for m in moments if m[0]["id"] not in prog or prog[m[0]["id"]]["due"] <= now]
    steps = []
    if moments:
        fixed = bool(done & ids)
        if fresh or fixed:
            # keep naming the moment you fixed today, not the next one
            it, g, _ = next((m for m in moments if m[0]["id"] in done), None) or fresh[0]
            steps.append({"kind": "moment", "title": "Fix a moment from your last games",
                          "text": f"Move {it['move_number']} against {it['opponent']}", "amount": "1 position",
                          "href": "/practice#fix", "done": fixed,
                          "queue": [] if fixed else [{"type": "exercise", "id": it["id"]}]})

    steps += _opening_steps(db, prog, now, order, level)
    rec = next((r for r in training.recommendations(agg, bank, prog) if r["kind"] in ("safety", "tactic")), None)
    if rec:
        kind, theme = rec["kind"], rec.get("theme")
        n_done = sum(1 for i in done if i in bank["items"] and i not in ids and training.matches(bank["items"][i], kind, theme, None))
        picked: list[str] = []
        skip = tuple(done | ids)
        while len(picked) < DRILLS - n_done:
            it = training.select_next(bank, prog, kind, theme, None, skip + tuple(picked), now)
            if not it:
                break
            picked.append(it["id"])
        if picked or n_done:
            title = "Blunder check" if kind == "safety" else rec["title"]
            text = "Keep your pieces safe" if kind == "safety" else "The theme that costs you most"
            steps.append({"kind": "drill", "title": title, "text": text, "why": rec["why"],
                          "amount": f"{len(picked)} position{'s' if len(picked) != 1 else ''}" if picked else f"{n_done} done",
                          "href": "/practice#drill", "done": not picked,
                          "queue": [{"type": "exercise", "id": i} for i in picked]})
    return {"steps": steps, "moments": fresh, "games": all_games, "tales": tales, "prog": prog}


def today(db, bank: dict, agg: Optional[dict], public: Callable[[dict], dict], order: Optional[str] = None,
          now: Optional[int] = None, skip: tuple = (), level: Optional[int] = None) -> dict:
    """`skip`: exercises you don't want to see now."""
    st = _state(db, bank, agg, order, now, level)
    pos = None
    moment = next((m for m in st["moments"] if m[0]["id"] not in skip), None)
    if moment:
        it, g, point = moment
        pos = {"item": public(it), "game": g, "point": point}
    last = [g for g in st["games"]][:3]
    tales = story.stories(db, [g["id"] for g in last])
    return {"position": pos, "plan": [{k: v for k, v in s.items() if k != "queue"} for s in st["steps"]],
            "left": sum(len(s["queue"]) for s in st["steps"]),
            "games": [{**g, "story": tales.get(g["id"])} for g in last],
            "total": len(st["games"]), "unreviewed": sum(1 for g in st["games"] if not g["reviewed"])}


def queue(db, bank: dict, agg: Optional[dict], order: Optional[str] = None, now: Optional[int] = None,
          level: Optional[int] = None) -> dict:
    """The steps of the plan that aren't done, one after the other. `step` says which step an entry belongs to."""
    st = _state(db, bank, agg, order, now, level)
    return {"queue": [{**q, "step": s["kind"], "step_title": s["title"]} for s in st["steps"] for q in s["queue"]],
            "plan": [{k: v for k, v in s.items() if k != "queue"} for s in st["steps"]]}
