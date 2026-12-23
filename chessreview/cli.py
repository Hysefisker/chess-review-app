"""Command line: chess-review [fetch | import-pgn | analyze | human | show | serve]. Without a command it opens the app."""
from __future__ import annotations

import argparse
import json
import os
import socket
import sqlite3
import sys
import threading
import urllib.request
import webbrowser
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from . import course, human, leela, modes, patterns
from .db import DB, DEFAULT_DB
from .chesscom import FetchError
from .engine import EngineCheck, EngineProblem, open_engine
from .fetching import SITES
from .pgnfile import ImportProblem, decode, import_pgn
from .review import BAD, MAX_SECONDS, analyze_game


def cmd_fetch(args, db: DB) -> None:
    months = None if args.all else args.months
    name, site, key = SITES["lichess" if args.lichess else "chess.com"]
    print(f"Fetching {'all' if months is None else f'the last {months} month(s) of'} games for {args.username} from {name}...")
    found = new = 0
    for games in site.batches(args.username, months):
        new += db.upsert_games(games)
        found += len(games)
        if sys.stdout and sys.stdout.isatty():
            print(f"\r  {found} games", end="", flush=True)
    db.set_setting(key, args.username)
    print(f"\r{found} games found, {new} new.")


def cmd_import(args, db: DB) -> None:
    done = import_pgn(db, decode(Path(args.file).read_bytes()), args.username)
    print(f"{done['found']} games in file, {done['new']} new.")
    if done["text"]:
        print(done["text"])


CPUS = os.cpu_count() or 2
# Measured best on 16 threads: 12 engines x 1 thread. A small processor keeps half for everything else you do.
DEFAULT_WORKERS = max(1, min(12, CPUS * 3 // 4 if CPUS > 4 else CPUS // 2))
# Many games: 2.2 times faster than 18. On 12 blitz games checked against depth 22 it finds 93 of 102 mistakes
# (18: 97) and all 57 that cost 15+ points of winning chances. A single game in the browser keeps depth 18.
BULK_DEPTH = 16
MAIA_THREADS = 2                         # PyTorch threads for Maia while the engines run


_OPENINGS: dict = {}  # per worker process: positions of the first moves, shared by its games


def _analyze_one(game_id: str, pgn: str, engine_path, depth: int, threads: int, max_time):
    with open_engine(engine_path, threads=threads) as engine:
        return game_id, analyze_game(pgn, engine, depth=depth, max_time=max_time, cache=_OPENINGS)


class HumanPass:
    """Adds Maia's view to reviews in this process (the model loads once, on first use)."""

    def __init__(self, enabled: bool, threads=None):
        self.maia = human.Maia(threads=threads) if enabled and human.available() else None
        if enabled and not self.maia:
            print("  (Maia-2 not installed: skipping the human view. pip install -e \".[human]\")")

    def __call__(self, game: dict, review: dict) -> dict:
        if self.maia:
            kind = human.model_kind(game.get("time_class"))
            human.add_human(review, game, self.maia.predictor(kind), kind)
        return review


def cmd_analyze(args, db: DB) -> None:
    ids = args.game_ids or db.unreviewed_ids()  # explicit ids are (re-)analysed
    if args.limit:
        ids = ids[:args.limit]
    if not ids:
        print("Nothing to analyze.")
        return
    engine = EngineCheck(args.engine)
    if problem := engine.check():
        raise problem
    engine_path = engine.path
    max_time = args.max_time or None
    print(f"Analyzing {len(ids)} game(s) at depth {args.depth} (max {max_time or '-'}s a position) "
          f"with {args.workers} worker(s) x {args.threads} thread(s) ({engine_path})")
    jobs = []
    for gid in ids:
        g = db.get_game(gid)
        if not g:
            print(f"  unknown game id: {gid}", file=sys.stderr)
            continue
        jobs.append((gid, g["pgn"]))
    games = {gid: db.get_game(gid) for gid, _ in jobs}
    add_human = HumanPass(not args.no_human, threads=MAIA_THREADS)
    lz = leela.Lc0() if not args.no_leela and leela.available() else None
    if lz:
        print(f"  + Leela ({lz.name}) for intuition vs calculation")
    inner = add_human

    def add_human(game, review):  # Maia, then Leela
        review = inner(game, review)
        return leela.add_leela(review, lz) if lz else review

    done = 0
    if args.workers <= 1:
        with open_engine(engine_path, threads=args.threads) as engine:
            for gid, pgn in jobs:
                try:
                    db.save_review(gid, add_human(games[gid], analyze_game(pgn, engine, depth=args.depth, max_time=max_time, cache=_OPENINGS)))
                    done += 1
                    print(f"  [{done}/{len(jobs)}] {gid}")
                except ValueError as e:
                    print(f"  skipped {gid}: {e}", file=sys.stderr)
    else:
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            futures = [pool.submit(_analyze_one, gid, pgn, engine_path, args.depth, args.threads, max_time)
                       for gid, pgn in jobs]
            for fut in as_completed(futures):
                try:
                    gid, review = fut.result()
                    db.save_review(gid, add_human(games[gid], review))
                    done += 1
                    print(f"  [{done}/{len(jobs)}] {gid}")
                except ValueError as e:
                    print(f"  skipped: {e}", file=sys.stderr)


def cmd_human(args, db: DB) -> None:
    """Add (or redo) Maia's human view on games that already have a Stockfish review."""
    if not human.available():
        sys.exit('Maia-2 is not installed. Run: pip install -e ".[human]"')
    ids = args.game_ids or db.reviewed_ids()
    todo = []
    for gid in ids:
        r = db.get_review(gid)
        if r is None:
            print(f"  {gid}: not analysed with Stockfish yet, skipping", file=sys.stderr)
        elif args.redo or args.game_ids or "human" not in r:
            todo.append((gid, r))
    if not todo:
        print("Every analysed game already has the human view (use --redo to recompute).")
        return
    add_human = HumanPass(True)
    for k, (gid, r) in enumerate(todo, 1):
        db.save_review(gid, add_human(db.get_game(gid), r))
        print(f"  [{k}/{len(todo)}] {gid}")


def cmd_show(args, db: DB) -> None:
    """Text summary of a reviewed game: your mistakes and their refutations."""
    g, r = db.get_game(args.game_id), db.get_review(args.game_id)
    if not g or not r:
        sys.exit("Unknown or unreviewed game.")
    mode = args.mode or modes.default_mode(g.get("time_class"))
    modes.derive(r, g, mode)
    print(f"{g['white']} ({g['white_elo']}) vs {g['black']} ({g['black_elo']})  {g['result']}  [{mode} mode]")
    for color in ("white", "black"):
        s = r["summary"][color]
        bad = ", ".join(f"{s['counts'][c]} {c}" for c in ("inaccuracy", "mistake", "blunder"))
        print(f"  {color:5}: accuracy {s['accuracy']}  ({bad})")
        h = r.get("human", {}).get("summary", {}).get(color)
        if h:
            print(f"         vs players rated ~{h['elo']}: {h['easy_miss']} easy miss(es), {h['hard']} hard to find, "
                  f"{h['unusual']} unusual, {h['natural']} natural; most typical move {h['typical']}% of the time")
    print()
    for p in r["plies"]:
        if p["classification"] not in BAD or (g["user_color"] and p["color"] != g["user_color"]):
            continue
        num = f"{p['move_number']}{'.' if p['color'] == 'white' else '...'}"
        was = f" (Stockfish: {p['engine_classification']})" if p["engine_classification"] != p["classification"] else ""
        print(f"{num}{p['san']}  [{p['classification'].upper()}{was}]  "
              f"{p['eval_before']['text']} -> {p['eval_after']['text']}")
        print(f"    best:  {p['best']['text']}  ({p['best']['eval']['text']})")
        if p["reply"]:
            print(f"    reply: {p['reply']['text']}")
        for n in (p["notes"] + [f["text"] for f in p["positional"]] + [m["text"] for m in p["motifs"]] + p["mode_notes"]
                  + p.get("human", {}).get("notes", []) + p.get("leela", {}).get("notes", [])):
            print(f"    - {n}")
        print()


def cmd_leela(args, db: DB) -> None:
    """Add (or redo) Leela's view on games that already have a Stockfish review."""
    if not leela.available():
        sys.exit("lc0 or its network not found. See the README (Leela).")
    ids = args.game_ids or db.reviewed_ids()
    engine = leela.Lc0()
    print(f"Leela: {engine.name} ({engine.path})")
    done = skipped = 0
    try:
        for k, gid in enumerate(ids, 1):
            r = db.get_review(gid)
            if r is None:
                print(f"  {gid}: not analysed with Stockfish yet, skipping", file=sys.stderr)
                continue
            if "leela" in r and not (args.redo or args.game_ids):
                skipped += 1
                continue
            db.save_review(gid, leela.add_leela(r, engine))
            done += 1
            print(f"  [{k}/{len(ids)}] {gid}", flush=True)
    finally:
        engine.close()
    print(f"Done: {done} game(s)" + (f", {skipped} already had Leela's view (use --redo)" if skipped else ""))


def cmd_patterns(args, db: DB) -> None:
    tc = None if args.time_class == "all" else args.time_class

    def progress(k, n):
        if k == 1 or k % 50 == 0 or k == n:
            print(f"\r  preparing games: {k}/{n}", end="" if k < n else "\n", flush=True)
    agg = patterns.report(db, tc, args.last, progress=progress)
    if not agg["games"]:
        print("No reviewed games" + (f" of type {tc}" if tc else "") + ".")
        return
    o = agg["overview"]
    print(f"{agg['games']} {tc or 'all'} games: +{o['wins']} ={o['draws']} -{o['losses']} ({o['score']}%), "
          f"rating {o['elo_first']} -> {o['elo_last']}, accuracy {o['accuracy']} (opponents {o['opp_accuracy']})\n")
    marks = {"weakness": "-", "strength": "+", "info": "*"}
    for f in agg["findings"]:
        print(f" {marks[f['kind']]} {f['text']}")
    print("\nMistakes and blunders per 100 moves (you / opponents):")
    for title, rows in (("phase", [{"label": k, **v} for k, v in agg["phases"].items()]),
                        ("clock left", agg["clock"]), ("time spent", agg["spent"])):
        print(f"  by {title}: " + ", ".join(f"{r['label']} {r['me']['errors_100']}/{r['opp']['errors_100']}" for r in rows))
    print("\nOpenings (games, score, your winning chances after move 12):")
    for key, title in (("white_reply", "As White"), ("black", "As Black")):
        rows = [r for r in agg["openings"][key] if r["games"] >= 5][:8]
        print(f"  {title}: " + "; ".join(f"{r['key']} {r['games']}, {r['score']:.0f}%, {r['win_after_opening']}%" for r in rows))


def _free(port: int) -> bool:
    with socket.socket() as s:
        if sys.platform != "win32":   # there it would allow two programs on one port
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
        return True


def _is_ours(url: str, db: DB) -> bool:
    """Is it Chess Review that answers there, with these games? (Another user of this computer may have one too.)"""
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url + "api/app", timeout=3) as r:
            return json.loads(r.read(4000)).get("games") == db.mark()
    except Exception:   # something that doesn't speak HTTP
        return False


def cmd_serve(args, db: DB) -> None:
    # packaging/launch.py waits at this port and nowhere else, and tries another one itself
    tries = 1 if os.environ.get("CHESS_REVIEW_ID") else 20
    for port in range(args.port, min(args.port + tries, 65536)):
        url = f"http://127.0.0.1:{port}/"
        if _free(port):
            break
        if _is_ours(url, db):
            print(f"Chess Review is already running at {url}")
            if args.open:
                webbrowser.open(url)
            return
    else:
        if tries == 1:
            sys.exit(f"Error: port {args.port} is in use.")
        sys.exit(f"Error: ports {args.port} to {port} are all in use. Try another one: --port 8000")

    print("Chess Review is starting...", flush=True)
    from werkzeug.serving import WSGIRequestHandler, make_server
    from .web import create_app

    class Quiet(WSGIRequestHandler):
        def log_request(self, *a) -> None:   # a line for every picture and click helps nobody
            if args.log:
                super().log_request(*a)

    app = create_app(db, engine_path=args.engine, default_depth=args.depth, threads=args.threads,
                     workers=args.workers, bulk_depth=args.bulk_depth)
    # made directly, not with app.run: that prints a warning meant for people who put a web site online
    server = make_server("127.0.0.1", port, app, threaded=True, request_handler=Quiet)
    threading.Thread(target=course.warm, args=(db,), daemon=True).start()
    threading.Thread(target=app.extensions["engine"].check, daemon=True).start()
    print(f"\n  Chess Review is ready: {url}\n\n  Keep this window open while you use it. Close it (or press Ctrl+C) to stop.",
          flush=True)
    if args.open:
        threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
    server.serve_forever()   # until Ctrl+C
    print("\nChess Review has stopped.")


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="chess-review", description="Deeper reviews of your own chess games.")
    p.add_argument("--db", default=DEFAULT_DB, help=f"SQLite database (default {DEFAULT_DB})")
    p.add_argument("--engine", help="Path to Stockfish (default: auto-detect)")
    sub = p.add_subparsers(dest="cmd", metavar="command",
                           help="What to do (without one: start the app and open it in the browser)")

    f = sub.add_parser("fetch", help="Download your games from Chess.com or Lichess")
    f.add_argument("username")
    f.add_argument("--months", type=int, default=3, help="How many recent months (default 3)")
    f.add_argument("--lichess", action="store_true", help="The name is a Lichess name (default: Chess.com)")
    f.add_argument("--all", action="store_true", help="Fetch your entire history")
    f.set_defaults(fn=cmd_fetch)

    i = sub.add_parser("import-pgn", help="Import games from a PGN file")
    i.add_argument("file")
    i.add_argument("--username", help="Your name in the PGN (to know which side you played)")
    i.set_defaults(fn=cmd_import)

    a = sub.add_parser("analyze", help="Run Stockfish over games (default: all unreviewed)")
    a.add_argument("game_ids", nargs="*")
    a.add_argument("--depth", type=int, default=BULK_DEPTH)
    a.add_argument("--limit", type=int, help="Analyze at most N games")
    a.add_argument("--workers", type=int, default=DEFAULT_WORKERS,
                   help=f"Games analysed in parallel (default: {DEFAULT_WORKERS} on this computer)")
    a.add_argument("--threads", type=int, default=1, help="Stockfish threads per worker")
    a.add_argument("--max-time", type=float, default=MAX_SECONDS,
                   help=f"Seconds a position may take at most (default {MAX_SECONDS:g}; 0: no cap)")
    a.add_argument("--no-human", action="store_true", help="Skip Maia's human view")
    a.add_argument("--no-leela", action="store_true", help="Skip Leela's intuition-vs-calculation view")
    a.set_defaults(fn=cmd_analyze)

    h = sub.add_parser("human", help="Add Maia's human view to already-analysed games")
    h.add_argument("game_ids", nargs="*")
    h.add_argument("--redo", action="store_true", help="Recompute it where it already exists")
    h.set_defaults(fn=cmd_human)

    s = sub.add_parser("show", help="Print your mistakes in a reviewed game")
    s.add_argument("game_id")
    s.add_argument("--mode", choices=sorted(modes.MODES), help="Default: blitz for bullet/blitz games, else standard")
    s.set_defaults(fn=cmd_show)

    lz = sub.add_parser("leela", help="Add Leela's view (intuition vs calculation) to analysed games")
    lz.add_argument("game_ids", nargs="*")
    lz.add_argument("--redo", action="store_true", help="Recompute it where it already exists")
    lz.set_defaults(fn=cmd_leela)

    pt = sub.add_parser("patterns", help="What keeps happening across your games (you vs your opponents)")
    pt.add_argument("--time-class", default="blitz", help="blitz (default), rapid, bullet or all")
    pt.add_argument("--last", type=int, help="Only your last N games")
    pt.set_defaults(fn=cmd_patterns)

    w = sub.add_parser("serve", help="Start the local web viewer")
    w.add_argument("--port", type=int, default=5000, help="Default 5000; the next free one if it is in use")
    w.add_argument("--open", action="store_true", help="Open the app in the browser")
    w.add_argument("--log", action="store_true", help="Print every request")
    w.add_argument("--depth", type=int, default=18)
    w.add_argument("--bulk-depth", type=int, default=BULK_DEPTH,
                   help=f"Search depth of 'Analyse them all' (default {BULK_DEPTH}; 14 is 2.5 times faster, 18 half as fast)")
    w.add_argument("--threads", type=int, default=min(2, CPUS), help="Stockfish threads for a game you analyse on its own")
    w.add_argument("--workers", type=int, default=DEFAULT_WORKERS,
                   help=f"Games analysed at once with 'Analyse them all' (default: {DEFAULT_WORKERS} on this computer)")
    w.set_defaults(fn=cmd_serve)

    argv = sys.argv[1:] if argv is None else list(argv)
    args = p.parse_args(argv)
    if not args.cmd:
        args = p.parse_args([*argv, "serve", "--open"])
    try:
        db = DB(args.db)
    except (OSError, sqlite3.Error) as e:
        sys.exit(f"Error: can't open your games in {args.db}: {e}")
    try:
        args.fn(args, db)
    except (FetchError, EngineProblem, ImportProblem, FileNotFoundError) as e:
        sys.exit(f"Error: {e}")


if __name__ == "__main__":
    main()
