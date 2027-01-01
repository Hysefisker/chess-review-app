"""Local web viewer (Flask). Binds to 127.0.0.1 only: it's a personal tool."""
from __future__ import annotations

import itertools
import queue
import time
import threading
import traceback
from typing import Optional

import chess
import chess.svg
from flask import Flask, Response, abort, jsonify, redirect, render_template, request
from werkzeug.exceptions import HTTPException

from . import course, daily, explore, human, leela, lessons, modes, patterns, story, training, traps
from . import getengine, security, update
from .db import DB
from .chesscom import FetchError, clean_name
from .engine import ENGINE_ERRORS, STOPPED, EngineCheck, EngineProblem, candidates, open_engine, open_shared
from .fetching import SITES, Fetcher, usernames
from .pgnfile import ImportProblem, import_pgn
from .review import analyze_game

BOARD_COLORS = {"square light": "#ebecd0", "square dark": "#739552",
                "square light lastmove": "#f5f682", "square dark lastmove": "#b9ca43"}


class Analyzer:
    """Works through a queue of games in the background.

    A job is "full" (Stockfish, then Maia's human view if installed) or "human"
    (only the human view, on top of an existing Stockfish review).

    Stockfish runs on several games at once (`workers`), one CPU thread each: that uses the whole
    processor, and is faster than one game with many threads. A game you ask for yourself goes before the
    ones of "analyse them all". Maia and Leela are models that load once, so they take the games one by one.
    """

    def __init__(self, db: DB, engine_path: Optional[str], threads: int, maia: Optional["human.Maia"],
                 lz: Optional["leela.Lc0"] = None, workers: int = 1):
        self.db, self.engine_path, self.threads, self.maia, self.lz = db, engine_path, threads, maia, lz
        self.q: "queue.PriorityQueue[tuple[int, int, str, int, str]]" = queue.PriorityQueue()
        self.models: "queue.PriorityQueue[tuple[int, int, str, int, str]]" = queue.PriorityQueue()
        self.status: dict[str, dict] = {}
        self.lock = threading.Lock()
        self.count = itertools.count()
        self.cache: dict = {}   # openings that several games share are analysed once
        self.engines: set = set()
        self.closing = False
        self.since, self.batch = 0.0, {}   # the games since the queue was last empty, for the time left
        for _ in range(max(1, workers)):
            threading.Thread(target=self._run, args=(self.q, self._engine), daemon=True).start()
        threading.Thread(target=self._run, args=(self.models, self._models), daemon=True).start()
        threading.Thread(target=self._close_after_main, daemon=True).start()

    def _close_after_main(self) -> None:
        """Python waits for running engines when it exits, so Ctrl+C has to stop them (see open_shared)."""
        threading.main_thread().join()
        self.closing = True
        for engine in list(self.engines):
            engine.close()

    def enqueue(self, game_id: str, depth: int, mode: str = "full", bulk: bool = False) -> dict:
        with self.lock:
            st = self.status.get(game_id)
            if st and st["state"] == "running" or st and st["state"] == "queued" and (bulk or not st["bulk"]):
                return st
            # a waiting game of the bulk run that you now ask for yourself: the old entry in the queue is skipped
            st = self.status[game_id] = {"state": "queued", "done": 0, "total": 0, "depth": depth, "mode": mode,
                                         "stage": "engine" if mode == "full" else "human", "bulk": bulk,
                                         "ticket": next(self.count)}
            if not any(s["state"] in ("queued", "running") for s in self.batch.values()):
                self.since, self.batch = time.time(), {}
            self.batch[game_id] = st
        (self.q if mode == "full" else self.models).put((int(bulk), st["ticket"], game_id, depth, mode))
        return st

    def get(self, game_id: str) -> Optional[dict]:
        return self.status.get(game_id)

    def overall(self) -> dict:
        """All the games you asked for, as one job, and about how long it still takes."""
        with self.lock:
            batch, since = list(self.batch.values()), self.since
        done = sum(s["state"] in ("done", "error") for s in batch)
        work = done + sum(min(1, s["done"] / s["total"]) for s in batch if s["state"] == "running" and s["total"])
        spent, left = time.time() - since, None
        if done < len(batch) and work > 0.3 and spent > 10:
            left = round(spent / work * (len(batch) - work))
        return {"running": done < len(batch), "done": done, "total": len(batch), "left_s": left}

    def _give_up(self, problem: EngineProblem) -> None:
        """Stockfish doesn't start, so the other games in the queue would fail one by one."""
        with self.lock:
            for st in self.status.values():
                if st["state"] == "queued" and st["mode"] == "full":
                    st["state"], st["error"] = "error", problem.text

    def _run(self, q: "queue.PriorityQueue", work) -> None:
        while not self.closing:
            bulk, ticket, game_id, depth, mode = q.get()
            st = self.status[game_id]
            with self.lock:
                if st["ticket"] != ticket or st["state"] in ("done", "error"):
                    continue
                st["state"] = "running"
            try:
                work(st, game_id, depth, mode, bulk)
            except EngineProblem as e:
                self._give_up(e)
                st["state"], st["error"] = "error", e.text
            except Exception as e:  # report any failure to the UI instead of dying
                if self.closing:
                    return
                traceback.print_exc()
                st["error"] = STOPPED if isinstance(e, ENGINE_ERRORS) else str(e)
                st["state"] = "error"

    def _engine(self, st: dict, game_id: str, depth: int, mode: str, bulk: int) -> None:
        def progress(done, total):
            st["done"], st["total"] = done, total
        game = self.db.get_game(game_id)
        for attempt in (1, 2):
            try:
                with open_engine(self.engine_path, threads=1 if bulk else self.threads, hash_mb=64 if bulk else 128) as engine:
                    self.engines.add(engine)
                    try:
                        review = analyze_game(game["pgn"], engine, depth=depth, progress=progress, cache=self.cache)
                    finally:
                        self.engines.discard(engine)
                break
            except ENGINE_ERRORS:   # it died halfway: once more, with a new one
                if attempt == 2 or self.closing:
                    raise
        self.db.save_review(game_id, review)  # usable even if the human pass fails
        if self.maia or self.lz:
            self.models.put((bulk, st["ticket"], game_id, depth, mode))
        else:
            st["state"] = "done"

    def _models(self, st: dict, game_id: str, depth: int, mode: str, bulk: int) -> None:
        def progress(done, total):
            st["done"], st["total"] = done, total
        game, review = self.db.get_game(game_id), self.db.get_review(game_id)
        # the Stockfish review is saved already, so in a full analysis these two may fail (a blocked lc0.exe, for one)
        try:
            if self.maia:
                st.update(stage="human", done=0, total=0)
                kind = human.model_kind(game.get("time_class"))
                human.add_human(review, game, self.maia.predictor(kind), kind, progress=progress)
                self.db.save_review(game_id, review)
        except Exception:
            if mode == "human" or self.closing:
                raise
            traceback.print_exc()
        try:
            if self.lz and mode == "full":
                st.update(stage="leela", done=0, total=0)
                leela.add_leela(review, self.lz, progress=progress)
                self.db.save_review(game_id, review)
        except Exception as e:
            if self.closing:
                raise
            traceback.print_exc()
            if isinstance(e, OSError):   # it can't start, so don't try it for every game
                self.lz = None
        st["state"] = "done"


class Trainer:
    """The puzzle bank (rebuilt when reviews change), the Patterns numbers behind the
    recommendations, and one Stockfish for checking answers that aren't in the stored lines."""

    def __init__(self, db: DB, engine_path: Optional[str]):
        self.db, self.engine_path = db, engine_path
        self.lock, self.engine_lock = threading.Lock(), threading.Lock()
        self._sig, self._bank, self._recs, self._agg, self._engine = None, None, None, None, None

    def _signature(self):
        with self.db.connect() as c:
            r = c.execute("SELECT COUNT(*) AS n, MAX(created_at) AS m FROM reviews").fetchone()
        return (r["n"], r["m"])

    def _main_class(self) -> Optional[str]:
        with self.db.connect() as c:
            r = c.execute("SELECT time_class, COUNT(*) AS n FROM games g JOIN reviews r ON r.game_id = g.id "
                          "GROUP BY time_class ORDER BY n DESC LIMIT 1").fetchone()
        return r["time_class"] if r else None

    def state(self):
        sig = self._signature()
        with self.lock:
            if self._bank is None or sig != self._sig:
                self._recs = training.load(self.db, None)
                self._bank = training.build_bank(self._recs)
                tc = self._main_class()
                try:
                    self._agg = patterns.report(self.db, tc) if sig[0] else None
                except Exception:  # recommendations still work from the bank alone
                    traceback.print_exc()
                    self._agg = None
                self._sig = sig
            return self._bank, self._recs, self._agg

    def check(self, item: dict, step: int, uci: str, engine: bool = True) -> dict:
        with self.engine_lock:
            try:
                if self._engine is None and engine:
                    self._engine = open_shared(self.engine_path)
                return training.check_move(item, step, uci, self._engine)
            except EngineProblem:
                return training.check_move(item, step, uci, None)
            except ENGINE_ERRORS:   # it died: judge this answer without it, and start a new one for the next
                self._engine.close()
                self._engine = None
                return training.check_move(item, step, uci, None)

    def use(self, path: str) -> None:
        """Another Stockfish from now on (one was installed while the app runs)."""
        with self.engine_lock:
            if self._engine:
                self._engine.close()
            self.engine_path, self._engine = path, None


def _level() -> Optional[int]:
    """How much of an opening to learn (1 must know, 2 solid; anything else is every line, see levels.py)."""
    return request.args.get("level", type=int)


def public_item(item: dict, step: int = 0) -> dict:
    """What the page needs to pose an exercise: no solution, only where to start and a hint."""
    board = training.position_at(item, step)
    keep = ("id", "kind", "themes", "fen", "game_id", "ply", "move_number", "color", "opponent", "opponent_elo",
            "end_time", "mine", "played_san", "played_class", "solved_in_game", "maia", "group", "path", "seen",
            "played", "main_san", "main_n", "mean_loss", "mate", "win", "win_after")
    out = {k: item[k] for k in keep if k in item}
    out.update(headline=training.headline(item), question=training.question(item), steps=(len(item["solution"]) + 1) // 2, legal=[m.uci() for m in board.legal_moves],
               turn="white" if board.turn == chess.WHITE else "black", check=board.is_check(),
               hint=chess.square_name(chess.Move.from_uci(item["solution"][2 * step]).from_square))
    return out


def reveal(item: dict) -> dict:
    keep = ("solution", "solution_san", "explain", "good_san", "played", "main_san", "mean_loss", "game_id", "ply", "played_san",
            "played_class", "maia", "leela", "game_ids", "win", "loss")
    return {k: item[k] for k in keep if k in item}


FETCH_WAIT = 120   # seconds a page waits for its games: a browser gives up after 300
NO_INSTALL = {"state": "idle", "percent": None, "error": None, "possible": False}


def create_app(db: DB, engine_path: Optional[str] = None, default_depth: int = 18, threads: int = 2,
               workers: int = 1, bulk_depth: Optional[int] = None) -> Flask:
    app = Flask(__name__)
    security.protect(app)
    update.register(app, db.mark())
    maia = human.Maia(threads=2 if workers > 1 else None) if human.available() else None
    lz = leela.Lc0() if leela.available() else None  # starts lc0 only when first used
    analyzer = Analyzer(db, engine_path, threads, maia, lz, workers)
    trainer = Trainer(db, engine_path)
    explorer = explore.Explorer(engine_path)
    fetcher = Fetcher(db)

    def use_engine(path: str) -> None:
        """No restart needed: everything that runs Stockfish takes this one from now on."""
        analyzer.engine_path = path
        trainer.use(path)
        explorer.use(path)

    engine = EngineCheck(engine_path, use_engine)
    app.extensions["engine"] = engine
    if not candidates(engine_path):
        engine.check()   # nothing to start, so the pages can say so at once
    getengine.register(app, engine.use)

    def engine_problem(again: bool = False) -> Optional[EngineProblem]:
        if install()["state"] == "running" and engine.problem:   # half a file is not a new Stockfish
            return engine.problem
        return engine.check(again)

    def install() -> dict:
        return getengine.status() if hasattr(getengine, "status") else NO_INSTALL

    def need_engine(again: bool = False) -> None:
        if problem := engine_problem(again):
            raise problem

    def body() -> dict:
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}

    def number(value, default: Optional[int] = None) -> Optional[int]:
        """A whole number from the page; nothing or null is the default."""
        if value is None or value == "":
            return default
        try:
            return int(value)
        except (TypeError, ValueError, OverflowError):
            abort(400)

    @app.errorhandler(EngineProblem)
    def no_engine(e):
        return jsonify({"error": e.text, "problem": e.problem}), 503

    @app.errorhandler(FetchError)
    def not_fetched(e):
        return jsonify({"error": str(e)}), e.code

    @app.errorhandler(ImportProblem)
    def not_imported(e):
        return jsonify({"error": str(e)}), 400

    @app.errorhandler(HTTPException)
    def http_error(e):
        if not request.path.startswith("/api/"):
            return e
        texts = {400: "The app could not read that request.", 404: "Not found.",
                 500: "Something went wrong. Try again, or restart Chess Review."}
        return jsonify({"error": texts.get(e.code, e.name)}), e.code

    @app.get("/api/setup")
    def api_setup():
        """Where a new user stands: names, games, Stockfish, and what is going on."""
        problem = engine_problem()
        return jsonify({"usernames": usernames(db), **db.counts(),
                        "engine": {"found": problem is None, "name": engine.name, "problem": problem and problem.problem,
                                   "text": problem and problem.text, "install": install()},
                        "analysis": analyzer.overall(), "fetch": fetcher.status()})

    @app.get("/")
    def today_page():
        return render_template("today.html", username=db.get_setting("username") or "", engine=not engine.problem)

    @app.get("/api/today")
    def api_today():
        """The start page: one position from your last games, today's plan, and those games."""
        bank, _, agg = trainer.state()
        return jsonify(daily.today(db, bank, agg, public_item, request.args.get("order"),
                                   skip=tuple(request.args.get("skip", "").split(",")), level=_level()))

    @app.get("/practice")
    def practice_page():
        return render_template("practice.html")

    @app.get("/api/practice/queue")
    def api_practice_queue():
        """What is left of today's plan, as one list of exercises and opening lines."""
        bank, _, agg = trainer.state()
        return jsonify(daily.queue(db, bank, agg, request.args.get("order"), level=_level()))

    @app.get("/progress")
    def progress_page():
        return render_template("progress.html")

    # the old names, for bookmarks
    @app.get("/train")
    def train_page():
        return redirect("/practice")

    @app.get("/patterns")
    def patterns_page():
        return redirect("/progress")

    @app.get("/games")
    def games_page():
        return render_template("games.html", username=db.get_setting("username") or "",
                               engine=not engine.problem, default_depth=default_depth)

    @app.get("/game/<game_id>")
    def game_page(game_id):
        if not db.get_game(game_id):
            abort(404)
        return render_template("game.html", game_id=game_id, default_depth=default_depth,
                               human_available=maia is not None)

    @app.get("/api/patterns")
    def api_patterns():
        tc = request.args.get("time_class", "blitz")
        last = request.args.get("last", type=int)
        return jsonify(patterns.report(db, None if tc == "all" else tc, last or None))

    @app.get("/api/train/overview")
    def api_train_overview():
        bank, recs, agg = trainer.state()
        prog = training.progress_map(db)
        themes = [{"tag": t, "label": lbl, "counts": training.counts(bank, prog, "tactic", t)}
                  for t, lbl in training.THEMES.items()]
        groups = []
        for g, grp in sorted(bank["groups"].items(), key=lambda kv: -kv[1]["games"]):
            if grp["games"] < 8:
                continue
            leaks = sorted((it for it in bank["items"].values() if it["kind"] == "opening" and it["group"] == g),
                           key=lambda it: -it["cost"])
            groups.append({**{k: grp[k] for k in ("key", "color", "games", "wins", "draws", "losses")},
                           "score": round(100 * (grp["wins"] + grp["draws"] / 2) / grp["games"], 1),
                           "counts": training.counts(bank, prog, "opening", group=g),
                           "guide": lessons.opening_guide(g, grp["color"]),
                           "main_line": training.main_lines(recs, g),
                           "leaks": [{"id": it["id"], "path": it["path"], "main_san": it["main_san"], "main_n": it["main_n"],
                                      "seen": it["seen"], "good_san": it["good_san"], "mean_loss": it["mean_loss"]}
                                     for it in leaks[:6]]})
        return jsonify({
            "games": bank["games"], "recommendations": training.recommendations(agg, bank, prog)[:6],
            "advice": training.opening_advice(agg), "themes": themes,
            "safety": training.counts(bank, prog, "safety"), "mine": training.counts(bank, prog, "tactic", "mine"),
            "openings": groups, "lessons": {k: v["title"] for k, v in lessons.TACTICS.items()},
            "done_today": sum(1 for p in prog.values() if p["last"] and p["last"] > time.time() - 86400),
            "learned": sum(1 for p in prog.values() if p["box"] >= 3)})

    @app.get("/api/train/next")
    def api_train_next():
        bank, _, _ = trainer.state()
        prog = training.progress_map(db)
        exclude = tuple(filter(None, request.args.get("exclude", "").split(",")))
        item = training.select_next(bank, prog, request.args.get("kind") or None, request.args.get("theme") or None,
                                    request.args.get("group") or None, exclude)
        if not item:
            return jsonify({"item": None})
        return jsonify({"item": public_item(item), "progress": prog.get(item["id"])})

    @app.get("/api/train/item/<path:item_id>")
    def api_train_item(item_id):
        bank, _, _ = trainer.state()
        item = bank["items"].get(item_id)
        if not item:
            abort(404)
        return jsonify({"item": public_item(item), "progress": training.progress_map(db).get(item_id)})

    @app.post("/api/train/move")
    def api_train_move():
        body = request.get_json(force=True)
        bank, _, _ = trainer.state()
        item = bank["items"].get(body.get("id"))
        if not item:
            abort(404)
        step = int(body.get("step", 0))
        if not 0 <= step < (len(item["solution"]) + 1) // 2:
            abort(400)
        res = trainer.check(item, step, str(body.get("uci", "")), engine=not engine_problem())
        if res.get("illegal"):
            return jsonify(res)
        board = training.position_at(item, step)
        board.push_uci(body["uci"])
        res["fen_after_move"], res["check_after_move"] = board.fen(), board.is_check()
        if res.get("reply"):
            board.push_uci(res["reply"]["uci"])
            nxt = public_item(item, step + 1)
            res.update(fen=board.fen(), legal=nxt["legal"], hint=nxt["hint"], check=nxt["check"])
        if res.get("done") or not res["ok"]:
            res["reveal"] = reveal(item)
        return jsonify(res)

    @app.get("/api/train/reveal/<path:item_id>")
    def api_train_reveal(item_id):
        bank, _, _ = trainer.state()
        item = bank["items"].get(item_id)
        if not item:
            abort(404)
        return jsonify(reveal(item))

    @app.post("/api/train/result")
    def api_train_result():
        body = request.get_json(force=True)
        bank, _, _ = trainer.state()
        if body.get("id") not in bank["items"]:
            abort(404)
        return jsonify(training.record(db, body["id"], bool(body.get("ok"))))

    @app.get("/api/train/lesson/<theme>")
    def api_train_lesson(theme):
        lesson = lessons.TACTICS.get(theme)
        if not lesson:
            abort(404)
        bank, _, _ = trainer.state()
        kind = "safety" if theme == "safety" else "tactic"
        its = [it for it in bank["items"].values() if it["kind"] == kind and (kind == "safety" or theme in it["themes"])]
        its.sort(key=lambda it: it["priority"])
        examples = [{"id": it["id"], "mine": it.get("mine"), "solved_in_game": it.get("solved_in_game"),
                     "opponent": it.get("opponent"), "move_number": it.get("move_number"), "end_time": it.get("end_time"),
                     "text": (it.get("explain") or [""])[0]} for it in its[:4]]
        return jsonify({"theme": theme, "kind": kind, **lesson, "examples": examples})

    # ---- opening courses
    @app.get("/openings")
    def openings_page():
        return render_template("repertoire.html")

    @app.get("/openings/<cid>")
    def course_page(cid):
        return render_template("openings.html", course=_course_id(cid), pack=course.TRAPS.get(cid, {}).get("opening", ""))

    @app.get("/api/courses")
    def api_courses():
        return jsonify(course.summaries(db, request.args.get("order"), _level()))

    def _course_id(cid):
        if cid not in course.BOOKS:
            abort(404)
        return cid

    @app.get("/traps")
    def traps_page():
        return render_template("traps.html")

    @app.get("/api/traps")
    def api_traps():
        return jsonify(traps.listing(db))

    @app.get("/api/course/<cid>")
    def api_course(cid):
        return jsonify(course.overview(db, _course_id(cid), request.args.get("order"), _level()))

    @app.get("/api/course/<cid>/line/<line_id>")
    def api_course_line(cid, line_id):
        data = course.public_line(db, _course_id(cid), line_id, request.args.get("order"), _level())
        if not data:
            abort(404)
        return jsonify(data)

    @app.get("/api/course/<cid>/next")
    def api_course_next(cid):
        exclude = tuple(filter(None, request.args.get("exclude", "").split(",")))
        lid = course.next_drill(db, _course_id(cid), request.args.get("chapter") or None, exclude,
                                include_new=request.args.get("new", "1") != "0", order=request.args.get("order"), level=_level())
        return jsonify({"line": lid})

    @app.post("/api/course/<cid>/result")
    def api_course_result(cid):
        body = request.get_json(force=True)
        try:
            return jsonify(course.record(db, _course_id(cid), str(body.get("line")), bool(body.get("ok"))))
        except KeyError:
            abort(404)

    # ---- leaving the course: any move, Stockfish's view, and playing on
    def _board(body):
        try:
            board = chess.Board(str(body.get("fen", "")))
        except ValueError:
            abort(400)
        if not board.is_valid():
            abort(400)
        return board

    @app.post("/api/explore/moves")
    def api_explore_moves():
        """The start position and the position after each move; `course` says where the course has it."""
        body = request.get_json(force=True)
        board = _board(body)
        cid = _course_id(body["course"]) if body.get("course") else None
        try:
            nodes = [explore.position(board)] + explore.play_moves(board, [str(u) for u in body.get("moves") or []])
        except ValueError:
            abort(400)
        for n in nodes:
            n["course"] = course.locate(course.load(cid), course.key(chess.Board(n["fen"]))) if cid else None
        return jsonify({"nodes": nodes})

    @app.post("/api/explore/analyse")
    def api_explore_analyse():
        need_engine()
        return jsonify(explorer.analyse(_board(request.get_json(force=True))))

    @app.post("/api/explore/reply")
    def api_explore_reply():
        body = request.get_json(force=True)
        board = _board(body)
        if board.is_game_over():
            abort(400)
        elo = number(body.get("elo"))
        need_engine()
        return jsonify({"uci": explorer.reply(board, elo or None).uci()})

    @app.post("/api/course/<cid>/why")
    def api_course_why(cid):
        """Why a move played in a drill isn't the course move, without giving that move away."""
        body = request.get_json(force=True)
        ln = course.load(_course_id(cid))["lines"].get(str(body.get("line")))
        i = body.get("index")
        if not ln or not isinstance(i, int) or not 0 <= i < len(ln["moves"]):
            abort(404)
        m = ln["moves"][i]
        board = chess.Board(m["fen_before"])
        try:
            move = chess.Move.from_uci(str(body.get("uci")))
        except ValueError:
            abort(400)
        if move not in board.legal_moves or move.uci() == m["uci"]:
            abort(400)
        need_engine()
        out = explorer.why(board, move, chess.Move.from_uci(m["uci"]))
        if other := course.other_trap(cid, ln, i, out["san"]):      # the same position can lead to several traps
            out.update(fine=True, reply=None, other=other)
        seen = course.your_games(db, cid)["positions"].get(m["key_before"])
        played = seen["played"].get(out["san"]) if seen else None
        out["your_games"] = {"times": played["games"], "of": seen["games"], "score": played["score"]} if played else None
        return jsonify(out)

    @app.get("/api/games")
    def api_games():
        """All games, or ?around=ID for that game and its neighbours (the sidebar of the review)."""
        games = db.list_games()
        if around := request.args.get("around"):
            i = next((i for i, g in enumerate(games) if g["id"] == around), 0)
            i = max(0, min(i - 6, len(games) - 15))
            games = games[i:i + 15]
        tales = story.stories(db, [g["id"] for g in games], build=False)
        checks = course.game_checks(db)
        for g in games:
            g["status"] = analyzer.get(g["id"])
            g["story"] = tales.get(g["id"])
            c = checks.get(g["id"])
            g["course"] = {"id": c["id"], "title": c["title"], "by": c["by"], "san": c.get("san"),
                           "number": c["at"] // 2 + 1, "white": c["at"] % 2 == 0} if c else None
        return jsonify(games)

    @app.get("/api/stories")
    def api_stories():
        """The one-line stories of a few games; /api/games only has the ones that were built before."""
        return jsonify(story.stories(db, request.args.get("ids", "").split(",")[:60]))

    @app.get("/api/game/<game_id>")
    def api_game(game_id):
        game = db.get_game(game_id)
        if not game:
            abort(404)
        pgn = game.pop("pgn")
        mode = request.args.get("mode") or modes.default_mode(game.get("time_class"))
        if mode not in modes.MODES:
            abort(400)
        review = db.get_review(game_id)
        if review:
            modes.derive(review, game, mode)
            review["turning_points"] = story.turning_points(review, game)
            review["story"] = story.tell(review, game)
        moves = None if review else explore.play_moves(chess.Board(), [m.uci() for m in explore.game_moves(pgn)])
        reached = course.game_checks(db).get(game_id)
        found = course.check_game(db, reached["id"], game_id) if reached else None
        return jsonify({"meta": game, "review": review, "moves": moves, "course": found, "status": analyzer.get(game_id),
                        "mode": mode, "modes": modes.MODES,
                        "default_mode": modes.default_mode(game.get("time_class"))})

    @app.post("/api/game/<game_id>/analyze")
    def api_analyze(game_id):
        if not db.get_game(game_id):
            abort(404)
        depth = number(body().get("depth")) or default_depth
        need_engine(again=True)
        return jsonify(analyzer.enqueue(game_id, max(6, min(depth, 40))))

    @app.post("/api/game/<game_id>/human")
    def api_human_pass(game_id):
        if not maia:
            return jsonify({"error": 'Maia-2 is not installed: pip install -e ".[human]"'}), 400
        if not db.get_review(game_id):
            return jsonify({"error": "Analyse the game with Stockfish first"}), 400
        return jsonify(analyzer.enqueue(game_id, default_depth, mode="human"))

    @app.get("/api/human")
    def api_human():
        """What players at a given rating play in a position (Maia-2), for the viewer's rating picker."""
        if not maia:
            return jsonify({"error": "Maia-2 is not installed"}), 400
        try:
            fen = chess.Board(request.args["fen"]).fen()
            elo, oppo = int(request.args["elo"]), int(request.args.get("oppo") or request.args["elo"])
        except (KeyError, ValueError):
            abort(400)
        kind = request.args.get("kind", "rapid")
        if kind not in ("blitz", "rapid"):
            abort(400)
        try:
            return jsonify(maia.top_moves(kind, fen, elo, oppo))
        except ValueError as e:  # e.g. no legal moves
            return jsonify({"error": str(e)}), 400

    @app.get("/api/game/<game_id>/status")
    def api_status(game_id):
        return jsonify(analyzer.get(game_id) or {"state": "idle"})

    @app.post("/api/analyze-unreviewed")
    def api_analyze_unreviewed():
        """The newest `limit` games without a review, or all of them. The same games again if you ask twice."""
        limit = number(body().get("limit"))
        if limit is not None and limit < 0:
            abort(400)
        ids = db.unreviewed_ids()[:limit]
        if ids:
            need_engine(again=True)
        for gid in ids:
            analyzer.enqueue(gid, bulk_depth or default_depth, bulk=True)
        return jsonify({"queued": len(ids)})

    @app.post("/api/fetch")
    def api_fetch():
        """Get games from Chess.com or Lichess. A job that takes minutes goes on after the answer, which then has
        "more": true; /api/setup says how far it is."""
        data = body()
        source = data.get("source") or "chess.com"
        if source not in SITES:
            abort(400)
        username = clean_name(str(data.get("username") or ""))
        if not username:
            return jsonify({"error": f"Enter your {SITES[source][0]} name"}), 400
        months = None if data.get("months") == "all" else max(1, min(number(data.get("months"), 3), 1200))
        job = fetcher.start(source, username, months)
        job["finished"].wait(FETCH_WAIT)
        counts = {"found": job["found"], "new": job["new"]}
        if job["error"]:
            return jsonify({"error": str(job["error"]), **counts}), job["error"].code
        return jsonify({**counts, "more": job["running"]})

    @app.post("/api/import")
    def api_import():
        """Games from a PGN file. `you` is the player we take for you, `text` says so when it was a guess."""
        data = body()
        if not isinstance(data.get("pgn"), str):
            abort(400)
        return jsonify(import_pgn(db, data["pgn"], clean_name(str(data.get("username") or ""))))

    @app.get("/piece/<code>.svg")
    def piece_svg(code):
        """One piece image, e.g. /piece/wN.svg, for the draggable board."""
        if len(code) != 2 or code[0] not in "wb" or code[1] not in "KQRBNP":
            abort(404)
        sym = code[1] if code[0] == "w" else code[1].lower()
        return Response(chess.svg.piece(chess.Piece.from_symbol(sym)), mimetype="image/svg+xml",
                        headers={"Cache-Control": "max-age=604800"})

    @app.get("/board.svg")
    def board_svg():
        try:
            board = chess.Board(request.args.get("fen", chess.STARTING_FEN))
        except ValueError:
            abort(400)
        lastmove = request.args.get("lastmove")
        arrows = []
        for spec in filter(None, request.args.get("arrows", "").split(",")):
            uci, _, color = spec.partition(":")
            try:
                m = chess.Move.from_uci(uci)
                arrows.append(chess.svg.Arrow(m.from_square, m.to_square, color=color or "green"))
            except ValueError:
                continue
        fill = {}
        for spec in filter(None, request.args.get("fill", "").split(",")):
            sq, _, color = spec.partition(":")
            try:
                fill[chess.parse_square(sq)] = color or "#ffcc0088"
            except ValueError:
                continue
        svg = chess.svg.board(
            board, fill=fill, coordinates=request.args.get("coords", "1") != "0",
            orientation=chess.BLACK if request.args.get("flip") == "1" else chess.WHITE,
            lastmove=chess.Move.from_uci(lastmove) if lastmove else None,
            check=board.king(board.turn) if board.is_check() else None,
            arrows=arrows, colors=BOARD_COLORS, size=int(request.args.get("size", 560)))
        return Response(svg, mimetype="image/svg+xml", headers={"Cache-Control": "max-age=86400"})

    return app
