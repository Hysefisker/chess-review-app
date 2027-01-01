"""Opening courses: lessons that step through every line, and drills that make you play them from memory.

A course is a PGN file in chessreview/courses/ with a description in <course>.json (one "game" per line, so any chess program can open it):

    [Chapter "nf6"]           chapter id (titles and intros are in COURSES below)
    [Id "nf6-e6-b6"]          stable line id (drill progress is stored under it)
    [Line "5...b6: ..."]      the line's title
    [Drill "no"]              optional: lesson only (warnings and old lines you shouldn't play)
    {summary}  1. Nf3 d5 2. e4 {note} ...

Every position where you are to move has exactly one course move across all drilled lines,
so a drill always has one right answer. tools/build_course.py checks that, and stores Stockfish's
evaluation of every position in <course>.evals.json; notes are written by hand, with a short
description computed from the board for moves that have none.
"""
from __future__ import annotations

import io
import json
import re
import threading
import time
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Optional

import chess
import chess.pgn

from . import levels, training, traps

COURSE_DIR = Path(__file__).parent / "courses"

# What a course is (title, plans, chapters and their introductions, the basics) is in courses/<id>.json:
#   order     place in the list of courses
#   start     the moves the course begins with; `starts` when there are several ways in, e.g. 1.e4 e6 and 1.e4 c6
#   plans     the tabs of the opening map. A plan with `choice` (index of the move that starts it) is another way to
#             play for you: its drills begin after that move, and it may want another move than the other plans.
#             Plans without `choice` are topics; together they have one answer per position.
#             map = the moves of the map's position; names/tips = texts per reply of the opponent
#   basics    the first chapter, where everything goes right: a picture (after so many half-moves) and one sentence
#   chapters  in course order; the first one holds the basics
def _courses() -> dict[str, dict]:
    out = {}
    for f in COURSE_DIR.glob("*.json"):
        if "." not in f.stem:   # not <id>.evals.json or <id>.freq.json
            out[f.stem] = {**json.loads(f.read_text(encoding="utf-8")), "file": f"{f.stem}.pgn"}
    return dict(sorted(out.items(), key=lambda kv: kv[1]["order"]))


COURSES = _courses()
TRAPS = traps.packs()               # trap collections (traps.py): read, studied and drilled like a course
BOOKS = {**COURSES, **TRAPS}
_loading = threading.RLock()
_matching = threading.Lock()

PIECE_NAMES = {chess.PAWN: "pawn", chess.KNIGHT: "knight", chess.BISHOP: "bishop", chess.ROOK: "rook",
               chess.QUEEN: "queen", chess.KING: "king"}
VALUES = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 100}
NAG_TEXT = {chess.pgn.NAG_GOOD_MOVE: "!", chess.pgn.NAG_MISTAKE: "?", chess.pgn.NAG_BRILLIANT_MOVE: "!!",
            chess.pgn.NAG_BLUNDER: "??", chess.pgn.NAG_SPECULATIVE_MOVE: "!?", chess.pgn.NAG_DUBIOUS_MOVE: "?!"}
MAX_GAME_PLIES = 40   # how far into your games positions are matched with the course
MARK_WORSE = 0.5      # an opponent's move gets ? or ?? only if it leaves them at least this many pawns worse off


# --------------------------------------------------------------------------- loading

def item_id(course_id: str, line_id: str) -> str:
    return f"course:{course_id}:{line_id}"


def key(board: chess.Board) -> str:
    """Position key without move counters, so transpositions match."""
    return board.epd()


def _key_of(fen: str) -> str:
    """The same key from a FEN: all but the two move counters."""
    return fen.rsplit(" ", 2)[0]


def load(course_id: str) -> dict:
    with _loading:   # two requests at once don't read the same course twice
        return _load(course_id)


def warm(db=None) -> None:
    """Read all courses and traps and find your games in them (some seconds); run in the background when the app starts, so the
    first page needn't wait."""
    for cid in COURSES:
        load(cid)
    if db:
        game_checks(db)
    for cid in TRAPS:
        load(cid)


@lru_cache(maxsize=None)
def _load(course_id: str) -> dict:
    meta = BOOKS[course_id]
    folder = traps.DIR if course_id in TRAPS else COURSE_DIR
    text = (folder / meta["file"]).read_text(encoding="utf-8")
    evals_path = folder / meta["file"].replace(".pgn", ".evals.json")
    evals = json.loads(evals_path.read_text(encoding="utf-8")) if evals_path.exists() else {}
    me = chess.WHITE if meta["color"] == "white" else chess.BLACK
    lines, nodes, known = [], {}, {}
    pgn = io.StringIO(text)
    while (game := chess.pgn.read_game(pgn)) is not None:
        if game.errors:
            raise ValueError(f"{meta['file']}: {game.headers.get('Id')}: {game.errors[0]}")
        h = game.headers
        line = {"id": h["Id"], "chapter": h["Chapter"], "title": h.get("Line", h["Id"]),
                "summary": " ".join(game.comment.split()), "drill": h.get("Drill", "yes") != "no",
                "plan": h.get("Plan", "main"), "moves": []}
        board, prev = game.board(), None
        fen, path = board.fen(), h.get("FEN", "")
        for node in game.mainline():
            mv = node.move
            path += mv.uci()
            if path not in known:       # lines share their first moves; working out a position is what takes the time
                before = board.copy(stack=False)
                san = board.san(mv)
                board.push(mv)
                after = board.fen()
                known[path] = {"ply": before.ply(), "san": san, "uci": mv.uci(), "color": "white" if before.turn else "black",
                               "number": before.fullmove_number, "fen_before": fen, "key_before": _key_of(fen), "mine": before.turn == me,
                               "fen": after, "key": _key_of(after), "auto": describe(before, mv, prev), "takes": before.is_capture(mv)}
            else:
                board.push(mv)
            m = {**known[path], "comment": " ".join(node.comment.split()), "nags": "".join(NAG_TEXT.get(n, "") for n in sorted(node.nags))}
            prev = mv if m.pop("takes") else None
            k, san, fen = m["key_before"], m["san"], m["fen"]
            line["moves"].append(m)
            n = nodes.setdefault(k, {"fen": m["fen_before"], "lines": [], "moves": {}})
            n["lines"].append(line["id"])
            n["moves"].setdefault(san, {"uci": mv.uci(), "lines": []})["lines"].append(line["id"])
            nodes.setdefault(m["key"], {"fen": fen, "lines": [], "moves": {}})
        lines.append(line)
    _share_notes(lines)
    by_id = {ln["id"]: ln for ln in lines}
    if len(by_id) != len(lines):
        raise ValueError(f"{meta['file']}: duplicate line ids")
    _annotate(lines, evals, me)
    chapters = [{**ch, "lines": [ln["id"] for ln in lines if ln["chapter"] == ch["id"]]} for ch in meta["chapters"]]
    freq_path = folder / meta["file"].replace(".pgn", ".freq.json")
    freq = json.loads(freq_path.read_text(encoding="utf-8")) if freq_path.exists() else None
    order = [lid for ch in chapters for lid in ch["lines"]]
    out = {"id": course_id, "meta": meta, "me": me, "lines": by_id, "order": order,
           "chapters": chapters, "nodes": nodes, "evals": evals, "freq": freq}
    if course_id in TRAPS:
        traps.prepare(out)
    _popularity(out)
    return out


def _share_notes(lines: list[dict]) -> None:
    """A move that several lines share needs its note and its mark (!, ?) in one of them only."""
    notes: dict[tuple, dict] = {}
    for ln in lines:
        for m in ln["moves"]:
            known = notes.setdefault((m["key_before"], m["san"]), {})
            for k in ("comment", "nags"):
                if m[k]:
                    known.setdefault(k, m[k])
    for ln in lines:
        for m in ln["moves"]:
            for k, v in notes[(m["key_before"], m["san"])].items():
                m[k] = m[k] or v


def _popularity(course: dict) -> None:
    """Where each line becomes unique, how many real games got there, and the order by that number.
    The basics stay first in their own order."""
    count: dict[tuple, int] = {}
    paths = {lid: [tuple(m["uci"] for m in ln["moves"][:i + 1]) for i in range(len(ln["moves"]))]
             for lid, ln in course["lines"].items()}
    for ps in paths.values():
        for p in ps:
            count[p] = count.get(p, 0) + 1
    freq = course["freq"]
    for lid, ln in course["lines"].items():
        ln["own"] = next((i for i, p in enumerate(paths[lid]) if count[p] == 1), len(ln["moves"]) - 1)
        ln["games"] = freq["positions"].get(ln["moves"][ln["own"]]["key"], 0) if freq else None
    first = course["chapters"][0]["lines"]
    rest = [lid for lid in course["order"] if lid not in first]
    course["popular"] = first + sorted(rest, key=lambda lid: -(course["lines"][lid]["games"] or 0))


def own_moves(course: dict, on: set[str]) -> dict[str, dict]:
    """For the lines you learn: where each becomes its own among them (`own`) and how many real games got there. With
    fewer lines that is earlier, and one line stands for more games: the only line after 2...d4 is for all of them."""
    if len(on) == len(course["lines"]):
        return {lid: {"own": ln["own"], "games": ln["games"]} for lid, ln in course["lines"].items()}
    count: dict[str, int] = {}
    paths = {}
    for lid in on:
        text, paths[lid] = "", []
        for m in course["lines"][lid]["moves"]:
            text += m["uci"]
            paths[lid].append(text)
            count[text] = count.get(text, 0) + 1
    out = {}
    for lid, ps in paths.items():
        moves = course["lines"][lid]["moves"]
        own = next((i for i, p in enumerate(ps) if count[p] == 1), len(ps) - 1)
        out[lid] = {"own": own, "games": course["freq"]["positions"].get(moves[own]["key"], 0) if course["freq"] else None}
    return out


def ordered(course: dict, order: Optional[str], on: Optional[set[str]] = None) -> list[str]:
    """The order in which lines are taught; with `on` (the lines you learn) only those."""
    if order != "popular" or not course["freq"]:
        return [lid for lid in course["order"] if on is None or lid in on]
    if on is None or len(on) == len(course["lines"]):
        return course["popular"]
    games, first = own_moves(course, on), course["chapters"][0]["lines"]
    return ([lid for lid in first if lid in on]
            + sorted((lid for lid in course["order"] if lid in on and lid not in first), key=lambda lid: -games[lid]["games"]))


def conflicts(course: dict) -> list[str]:
    """Positions where drilled lines want different moves from you (a drill must have one answer): within a plan
    that is another way to play, and over all the other plans together."""
    plans = course["meta"]["plans"]
    groups = [[p for p in plans if not plans[p]["choice"]]] + [[p] for p in plans if plans[p]["choice"]]
    out = []
    for k, n in course["nodes"].items():
        board = chess.Board(n["fen"])
        if board.turn != course["me"]:
            continue
        for group in groups:
            drilled = set()
            for san, mv in n["moves"].items():
                for lid in mv["lines"]:
                    ln = course["lines"][lid]
                    at = next(i for i, m in enumerate(ln["moves"]) if m["key_before"] == k)
                    if ln["drill"] and ln["plan"] in group and at > (plans[ln["plan"]]["choice"] or -1):
                        drilled.add(san)
            if len(drilled) > 1:
                out.append(f"{'/'.join(group)}: {n['fen']}: {sorted(drilled)}")
    return out


# --------------------------------------------------------------------------- notes

def describe(board: chess.Board, move: chess.Move, prev: Optional[chess.Move] = None) -> str:
    """A short, factual description of a move, for moves without a written note. `prev` is the move
    before it if that was a capture (so taking on the same square is taking back)."""
    piece = board.piece_at(move.from_square)
    if piece is None:
        return ""
    name = PIECE_NAMES[piece.piece_type]
    to = chess.square_name(move.to_square)
    parts = []
    if board.is_castling(move):
        parts.append("Castles " + ("kingside" if chess.square_file(move.to_square) > 4 else "queenside")
                     + ": the king gets safe and the rook comes towards the centre.")
    else:
        captured = board.piece_at(move.to_square)
        if board.is_en_passant(move):
            parts.append(f"Takes the pawn en passant on {to}.")
        elif captured:
            again = prev is not None and prev.to_square == move.to_square and piece.piece_type != chess.KING
            parts.append(f"The {name} {'takes back' if again else 'takes the ' + PIECE_NAMES[captured.piece_type]} on {to}.")
        elif piece.piece_type == chess.PAWN:
            parts.append(f"Pawn to {to}.")
        else:
            home = chess.square_rank(move.from_square) in (0, 7)
            if home and piece.piece_type in (chess.KNIGHT, chess.BISHOP):
                parts.append(f"Develops the {name} to {to}.")
            else:
                parts.append(f"The {name} goes to {to}.")
        if move.promotion:
            parts.append(f"Promotes to a {PIECE_NAMES[move.promotion]}.")
    after = board.copy(stack=False)
    after.push(move)
    if after.is_checkmate():
        parts.append("Checkmate.")
        return " ".join(parts)
    if after.is_check():
        parts.append("Check.")
    # newly attacked enemy pieces that are worth more than the mover or undefended
    them = not piece.color
    attacked = []
    for sq in after.attacks(move.to_square):
        target = after.piece_at(sq)
        if not target or target.color != them or target.piece_type == chess.KING:
            continue
        if sq in board.attacks(move.from_square) and not board.is_castling(move):
            continue
        defended = bool(after.attackers(them, sq))
        if VALUES[target.piece_type] > VALUES[piece.piece_type] or not defended:
            attacked.append(f"the {PIECE_NAMES[target.piece_type]} on {chess.square_name(sq)}")
    if attacked:
        fork = len(attacked) >= 2 and not any("pawn" in a for a in attacked) and not _hanging(after, move.to_square)
        names = attacked[0] if len(attacked) == 1 else ", ".join(attacked[:-1]) + " and " + attacked[-1]
        parts.append(f"{'Forks' if fork else 'Attacks'} {names}.")
    if len(parts) == 1 and not board.is_castling(move) and not board.is_capture(move):
        parts += _purpose(board, after, move, piece)
    return " ".join(parts)


def _hanging(board: chess.Board, sq: int) -> bool:
    """Can the other side win something on this square: attacked by a cheaper piece, or attacked and unprotected."""
    p = board.piece_at(sq)
    hitters = board.attackers(not p.color, sq)
    if not hitters:
        return False
    cheapest = min(VALUES[board.piece_at(h).piece_type] for h in hitters)
    return cheapest < VALUES[p.piece_type] or not board.attackers(p.color, sq)


def _purpose(board: chess.Board, after: chess.Board, move: chess.Move, piece: chess.Piece) -> list[str]:
    """Why a quiet move may be useful, from what changes on the board. At most one reason, the most concrete first."""
    us, frm, to = piece.color, move.from_square, move.to_square
    if piece.piece_type not in (chess.PAWN, chess.KING) and _hanging(board, frm) and not _hanging(after, to):
        return ["It was under attack."]
    saved = [sq for sq in chess.SquareSet(board.occupied_co[us]) if sq != frm and board.piece_type_at(sq) != chess.KING
             and _hanging(board, sq) and not _hanging(after, sq)]
    if saved:
        sq = max(saved, key=lambda q: VALUES[board.piece_type_at(q)])
        verb = "Protects" if to in after.attackers(us, sq) else "Covers"
        return [f"{verb} the {PIECE_NAMES[board.piece_type_at(sq)]} on {chess.square_name(sq)}, which was under attack."]
    if piece.piece_type == chess.PAWN:
        for sq in board.pieces(chess.BISHOP, us):
            if sq == chess.square(chess.square_file(sq), 0 if us else 7) and not board.attacks(sq) & ~board.occupied_co[us] \
                    and after.attacks(sq) & ~after.occupied_co[us]:
                return [f"Opens the way out for the bishop on {chess.square_name(sq)}."]
        if chess.square_file(to) in (3, 4) and chess.square_rank(to) in (3, 4):
            return ["Takes space in the centre."]
    if piece.piece_type == chess.ROOK and chess.square_file(frm) != chess.square_file(to):
        pawns = {after.piece_at(sq).color for sq in chess.SquareSet(chess.BB_FILES[chess.square_file(to)])
                 if after.piece_type_at(sq) == chess.PAWN}
        if us not in pawns:
            kind = "half-open" if pawns else "open"
            return [f"The {chess.FILE_NAMES[chess.square_file(to)]}-file is {kind}."]
    return []


def _score(ev: Optional[dict]) -> Optional[float]:
    """White's view in pawns; mates count as 100."""
    if not ev:
        return None
    if ev.get("mate") is not None:
        return 100.0 if ev["mate"] > 0 else -100.0
    return ev["cp"] / 100


def _annotate(lines: list[dict], evals: dict, me: chess.Color) -> None:
    """Attach Stockfish's view: eval after each move, the loss against the best move, and a ? for the opponent's errors."""
    for line in lines:
        for m in line["moves"]:
            ev_b, ev_a = evals.get(m["key_before"]), evals.get(m["key"])
            m["eval"] = ev_a
            m["best"] = ev_b.get("best") if ev_b else None
            sb, sa = _score(ev_b), _score(ev_a)
            if sb is None or sa is None:
                m["loss"] = None
                continue
            loss = (sb - sa) if m["color"] == "white" else (sa - sb)
            m["loss"] = round(max(0.0, min(loss, 99.0)), 2)
            # mark the opponent's errors, but not sound moves that are merely worse than the best one
            # (2...c6 is fine for Black even if 2...dxe4 is better): only when the mover ends up worse off
            after_for_mover = sa if m["color"] == "white" else -sa
            if not m["nags"] and not m["mine"] and m["best"] != m["san"] and after_for_mover <= -MARK_WORSE:
                if loss >= 3:
                    m["nags"] = "??"
                elif loss >= 1.2:
                    m["nags"] = "?"


# --------------------------------------------------------------------------- your games

OPENING_SCHEMA = """
CREATE TABLE IF NOT EXISTS game_opening (
    game_id TEXT PRIMARY KEY REFERENCES games(id) ON DELETE CASCADE,
    moves TEXT NOT NULL
);
"""


class _Opening(chess.pgn.BaseVisitor):
    """Reads only the first moves of a game: with thousands of games, reading them to the end takes most of the time."""
    class Enough(Exception):
        pass

    def __init__(self):
        self.moves: list[chess.Move] = []

    def visit_header(self, name, value):
        if name == "FEN" and value != chess.STARTING_FEN:   # it doesn't begin at the start position, so no course has it
            raise self.Enough

    def begin_variation(self):
        return chess.pgn.SKIP

    def visit_move(self, board, move):
        self.moves.append(move)
        if len(self.moves) >= MAX_GAME_PLIES:
            raise self.Enough

    def result(self):
        return self.moves


def _game_moves(pgn_text: str) -> list[chess.Move]:
    opening = _Opening()
    try:
        chess.pgn.read_game(io.StringIO(pgn_text), Visitor=lambda: opening)
    except _Opening.Enough:
        pass
    return opening.moves


def read_openings(db) -> None:
    """Read the first moves of the games that are new, once: with thousands of games that takes seconds."""
    with db.connect() as c:
        c.executescript(OPENING_SCHEMA)
        new = c.execute("SELECT id, pgn FROM games WHERE id NOT IN (SELECT game_id FROM game_opening)").fetchall()
    rows = []
    for r in new:
        try:
            rows.append((r["id"], " ".join(m.uci() for m in _game_moves(r["pgn"]))))
        except (ValueError, AttributeError):
            rows.append((r["id"], ""))
    if rows:
        with db.connect() as c:
            c.executemany("INSERT OR IGNORE INTO game_opening(game_id, moves) VALUES(?, ?)", rows)


_move = lru_cache(maxsize=None)(chess.Move.from_uci)


@lru_cache(maxsize=50000)   # most games begin like others
def _key_after(moves: tuple[chess.Move, ...]) -> str:
    board = chess.Board()
    for mv in moves:
        board.push(mv)
    return key(board)


def your_games(db, course_id: str) -> dict:
    """Your games as the course's colour, matched with the course positions.

    Returns per position key: how many games reached it, your score from there, and what you played
    (when it was your move). Cached in memory per database state.
    """
    with db.connect() as c:
        stamp = c.execute("SELECT COUNT(*), MAX(imported_at) FROM games").fetchone()
    with _matching:   # pages ask for the same at once
        return _your_games(db, course_id, tuple(stamp))


@lru_cache(maxsize=32)
def _your_games(db, course_id: str, _stamp: tuple) -> dict:
    course = load(course_id)
    color = course["meta"]["color"]
    keys = set(course["nodes"])
    read_openings(db)
    with db.connect() as c:
        rows = c.execute("SELECT id, moves, result, end_time FROM games JOIN game_opening ON game_id = id "
                         "WHERE user_color = ?", (color,)).fetchall()
    stats: dict[str, dict] = {}
    checks: dict[str, dict] = {}
    for r in rows:
        moves = [_move(u) for u in r["moves"].split()]
        score = _score_for(r["result"], color)
        # 1.e4 d5 2.Nf3 reaches the course by another road, so its first moves may be unknown positions
        first = _reaches(course, moves)
        if first is None:
            continue
        checks[r["id"]] = _check(course, moves, first)
        board = chess.Board()
        for mv in moves:
            k = key(board)
            if k not in keys:
                if board.ply() < first:
                    board.push(mv)
                    continue
                break
            s = stats.setdefault(k, {"games": 0, "points": 0.0, "played": {}})
            s["games"] += 1
            s["points"] += score if score is not None else 0.5
            if board.turn == course["me"]:
                san = board.san(mv)
                p = s["played"].setdefault(san, {"games": 0, "points": 0.0, "last": None})
                p["games"] += 1
                p["points"] += score if score is not None else 0.5
                p["last"] = max(p["last"] or 0, r["end_time"] or 0)
            board.push(mv)
    for s in stats.values():
        s["score"] = round(100 * s["points"] / s["games"], 1)
        for p in s["played"].values():
            p["score"] = round(100 * p["points"] / p["games"], 1)
    return {"games": len(checks), "positions": stats, "checks": checks}


def start_keys(course: dict) -> list[tuple[str, int]]:
    """The positions the course begins with, and after how many half-moves."""
    if "starts" not in course:
        course["starts"] = []
        for text in course["meta"].get("starts") or [course["meta"]["start"]]:
            board = chess.Board()
            for san in re.sub(r"\d+\.+", " ", text).split():
                board.push_san(san)
            course["starts"].append((key(board), board.ply()))
    return course["starts"]


def _reaches(course: dict, moves: list[chess.Move]) -> Optional[int]:
    """After how many half-moves a game stands in a start position of the course (None if it never does)."""
    return min((n for k, n in start_keys(course) if n <= len(moves) and _key_after(tuple(moves[:n])) == k), default=None)


def covered(ucis: list[str], color: Optional[str]) -> set[int]:
    """Your moves (as indexes) from positions an opening course has an answer for, right or wrong."""
    return _in_course(ucis, color)[0]


def book_plies(ucis: list[str], color: Optional[str]) -> set[int]:
    """Which of your moves in a game (as indexes) are moves an opening course teaches."""
    return _in_course(ucis, color)[1]


def _in_course(ucis: list[str], color: Optional[str]) -> tuple[set[int], set[int]]:
    known: set[int] = set()
    out: set[int] = set()
    for cid, meta in COURSES.items():
        if meta["color"] != color:
            continue
        course = load(cid)
        moves, board = [], chess.Board()
        for mv in map(chess.Move.from_uci, ucis[:MAX_GAME_PLIES]):
            if mv not in board.legal_moves:   # a review that doesn't begin at the start position
                break
            moves.append(mv)
            board.push(mv)
        first = _reaches(course, moves)
        if first is None:
            continue
        board = chess.Board()
        for i, mv in enumerate(moves):
            if board.turn == course["me"]:
                n = course["nodes"].get(key(board))
                taught = n["moves"].get(board.san(mv)) if n else None
                if i < first or (n and n["moves"]):
                    known.add(i)
                if i < first or (taught and any(course["lines"][lid]["drill"] for lid in taught["lines"])):
                    out.add(i)
            board.push(mv)
    return known, out


def _check(course: dict, moves: list[chess.Move], first: int) -> dict:
    """How long a game followed the course: `at` is the index of the first move the course doesn't have (or where
    the course or the game ended) and `by` who played it: you, opponent, end (the course stops here) or game."""
    board = chess.Board()
    for i, mv in enumerate(moves):
        k = key(board)
        if i >= first:
            n = course["nodes"].get(k)
            if not n or not n["moves"]:
                return {"at": i, "by": "end", "key": k, "first": first}
            san = board.san(mv)
            if san not in n["moves"]:
                board.push(mv)   # another order of moves can lead back into the course
                back = course["nodes"].get(key(board))
                board.pop()
                if board.turn != course["me"] and back and back["moves"]:
                    board.push(mv)
                    continue
                return {"at": i, "by": "you" if board.turn == course["me"] else "opponent", "key": k, "san": san,
                        "uci": mv.uci(), "first": first}
        board.push(mv)
    return {"at": len(moves), "by": "game", "key": key(board), "first": first}


def check_game(db, course_id: str, game_id: str) -> Optional[dict]:
    """Where one of your games left the course, what the course plays there and the line that teaches it."""
    course = load(course_id)
    yg = your_games(db, course_id)
    c = yg["checks"].get(game_id)
    if not c:
        return None
    n = course["nodes"][c["key"]]
    lines = [lid for lid in course["popular"] if lid in n["lines"] or course["lines"][lid]["moves"][-1]["key"] == c["key"]]
    # the solid way first, and lines you can drill first
    lines.sort(key=lambda lid: (course["lines"][lid]["plan"] != "main", not course["lines"][lid]["drill"]))
    best = course["lines"][lines[0]]
    at = next((i for i, m in enumerate(best["moves"]) if m["key_before"] == c["key"]), len(best["moves"]))
    out = {"id": course_id, "title": course["meta"]["title"], "at": c["at"], "by": c["by"], "san": c.get("san"),
           "uci": c.get("uci"), "number": c["at"] // 2 + 1, "line": best["id"], "line_title": best["title"], "index": at,
           "drill": best["drill"], "moves": []}
    if c["by"] == "you":
        for san, mv in n["moves"].items():
            lid = next(lid for lid in lines if lid in mv["lines"])
            m = next(m for m in course["lines"][lid]["moves"] if m["key_before"] == c["key"])
            plan = course["lines"][lid]["plan"]
            out["moves"].append({"san": san, "uci": mv["uci"], "line": lid, "plan": course["meta"]["plans"][plan]["title"],
                                 "drill": course["lines"][lid]["drill"], "eval": m["eval"], "text": m["comment"] or m["auto"]})
        out["moves"].sort(key=lambda m: lines.index(m["line"]))
        pos = yg["positions"][c["key"]]
        out["times"], out["of"] = pos["played"][c["san"]]["games"], pos["games"]
    return out


def _score_for(result: Optional[str], color: str) -> Optional[float]:
    if result == "1/2-1/2":
        return 0.5
    if result in ("1-0", "0-1"):
        return 1.0 if (result == "1-0") == (color == "white") else 0.0
    return None


# --------------------------------------------------------------------------- views

def branch_ply(course: dict, line: dict) -> int:
    """Index of the first move that no earlier line in the course plays: where this line starts being its own."""
    seen: set[tuple[str, str]] = set()
    for lid in course["order"]:
        if lid == line["id"]:
            break
        for m in course["lines"][lid]["moves"]:
            seen.add((m["key_before"], m["san"]))
    for i, m in enumerate(line["moves"]):
        if (m["key_before"], m["san"]) not in seen:
            return i
    return len(line["moves"]) - 1


def other_trap(cid: str, line: dict, i: int, san: str) -> Optional[str]:
    """The name of another trap of this pack that plays `san` where `line` plays its move i."""
    if cid not in TRAPS:
        return None
    k = line["moves"][i]["key_before"]
    return next((ln["title"] for ln in load(cid)["lines"].values() if ln is not line
                 and any(m["mine"] and m["key_before"] == k and m["san"] == san for m in ln["moves"])), None)


def drill_start(line: dict, branch: int, choice: Optional[int] = None) -> int:
    """Where a drill begins: your last move before the line becomes its own, so you set up the position yourself,
    but after the move that starts the plan (`choice`), since other plans play something else there."""
    if "trap" in line:              # the same position can lead to several traps, so begin where only this one is left, if it isn't set by then
        return line["trap"]["from"]
    i = branch if line["moves"][branch]["mine"] else branch - 1
    return max(i, 0 if choice is None else choice + 2)


def locate(course: dict, k: str) -> Optional[dict]:
    """A line and move number that reach this position, or None if the course doesn't have it."""
    n = course["nodes"].get(k)
    lid = next(iter(n["lines"]), None) if n else None
    if not lid:
        return None
    at = next(i for i, m in enumerate(course["lines"][lid]["moves"]) if m["key_before"] == k)
    return {"line": lid, "title": course["lines"][lid]["title"], "at": at}


def line_status(prog: Optional[dict], now: Optional[int] = None) -> str:
    now = now or int(time.time())
    if not prog:
        return "new"
    if prog["due"] <= now:
        return "due"
    return "learned" if prog["box"] >= 3 else "learning"


def last_course(db) -> Optional[str]:
    """The course you drilled last."""
    with db.connect() as c:
        c.executescript(LOG_SCHEMA)
        rows = c.execute("SELECT item_id FROM course_log ORDER BY ts DESC, rowid DESC").fetchall()
    return next((cid for r in rows if (cid := r["item_id"].split(":")[1]) in COURSES), None)


def in_use(prog: dict) -> set[str]:
    """The courses you have drilled lines of."""
    return {k.split(":")[1] for k in prog if k.startswith("course:")}


def game_checks(db) -> dict[str, dict]:
    """Per game of yours that reached a course: that course and where the game left it. Of several courses, the one
    that knows most of the game. A course you haven't begun doesn't complain when you play something else in the first
    moves: 1.e4 c5 2.d4 leaves the Sicilian course only for someone who learns it."""
    used = in_use(training.progress_map(db))
    out: dict[str, dict] = {}
    for cid, meta in COURSES.items():
        for gid, c in your_games(db, cid)["checks"].items():
            yours_next = (c["first"] % 2 == 0) == (meta["color"] == "white")
            if c["by"] == "you" and yours_next and c["at"] - c["first"] < 3 and cid not in used:
                continue
            if gid not in out or c["at"] > out[gid]["at"]:
                out[gid] = {**c, "id": cid, "title": meta["title"]}
    return out


def active(course: dict, prog: dict, level: Optional[int]) -> set[str]:
    """The lines you learn at this level, and those you have already drilled."""
    prefix = item_id(course["id"], "")
    return levels.lines_at(course, level, {k[len(prefix):] for k in prog if k.startswith(prefix)})


def _picture(course: dict, lid: str, own: int) -> dict:
    """A line as a small board: where it becomes its own, or the best moment of a basic lesson."""
    ln = course["lines"][lid]
    basics = course["meta"]["basics"].get(lid)
    shown = ln["moves"][basics["show"] - 1 if basics else own]
    return {"id": lid, "title": ln["title"], "text": branch_text(ln["moves"], own), "fen": shown["fen"], "last": shown["uci"]}


def summaries(db, order: Optional[str] = None, level: Optional[int] = None) -> list[dict]:
    """All courses for the first page of the openings: what each answers, how common it is and how much you know.
    Counts and the next lines are those of the level (see levels.py)."""
    prog, now, recent = training.progress_map(db), int(time.time()), last_course(db)
    out = []
    for cid, meta in COURSES.items():
        course = load(cid)
        on = active(course, prog, level)
        st = {lid: line_status(prog.get(item_id(cid, lid)), now) for lid in ordered(course, order, on) if course["lines"][lid]["drill"]}
        got = list(st.values())
        new = [lid for lid, s in st.items() if s == "new"]
        own = own_moves(course, on)
        board = chess.Board()
        for san in meta["picture"].split():
            last = board.push_san(san)
        yg = your_games(db, cid)
        out.append({"id": cid, "title": meta["title"], "color": meta["color"], "about": meta["about"], "against": meta["against"], "share": meta["share"],
                    "group": meta["group"], "fen": board.fen(), "last": last.uci(), "lines": len(course["lines"]),
                    "chapters": len(course["chapters"]), "counts": {s: got.count(s) for s in ("new", "due", "learning", "learned")} | {"total": len(got)},
                    "next": {"id": new[0], "title": course["lines"][new[0]]["title"]} if new else None,
                    "queue": [_picture(course, lid, own[lid]["own"]) for lid in new[:4]], "levels": levels.choices(course), "recent": cid == recent,
                    "met": yg["games"]})
    return out


def overview(db, course_id: str, order: Optional[str] = None, level: Optional[int] = None) -> dict:
    course = load(course_id)
    pack = course_id in TRAPS       # a trap collection has no map and no levels
    prog = training.progress_map(db)
    yg = your_games(db, course_id)
    now = int(time.time())
    on = active(course, prog, level)
    mine = own_moves(course, on)
    chapters = []
    totals = {"new": 0, "due": 0, "learning": 0, "learned": 0, "lesson": 0}
    for ch in course["chapters"]:
        rows = []
        for lid in ch["lines"]:
            ln = course["lines"][lid]
            own, games = (mine.get(lid) or ln)["own"], (mine.get(lid) or ln)["games"]
            b = branch_ply(course, ln)
            st = line_status(prog.get(item_id(course_id, lid)), now) if ln["drill"] else "lesson"
            if lid in on:
                totals[st] += 1
            met = yg["positions"].get(ln["moves"][b]["key"], {}) if ln["moves"] else {}
            p = prog.get(item_id(course_id, lid))
            rows.append({"id": lid, "title": ln["title"], "drill": ln["drill"], "status": st,
                         "seen": p["seen"] if p else 0, "correct": p["correct"] if p else 0,
                         "moves": len(ln["moves"]), "branch": b,
                         "branch_text": branch_text(ln["moves"], own), "plan": ln["plan"], "games": games,
                         "share": round(100 * games / course["freq"]["games"], 2) if course["freq"] else None,
                         "level": 1 if pack else levels.ranking(course)["level"][lid], "trap": ln.get("trap"), "on": lid in on,
                         "instead": levels.instead(course, lid, level) if lid not in on else None,
                         "met": met.get("games", 0), "met_score": met.get("score")})
            basics = course["meta"]["basics"].get(lid)
            if ln["moves"]:   # the picture of the line: where it becomes its own, or the best moment of a basic lesson
                rows[-1] |= {k: v for k, v in _picture(course, lid, own).items() if k in ("fen", "last")}
            if basics:
                rows[-1]["text"] = basics["text"]
        chapters.append({k: ch[k] for k in ("id", "title", "intro", "moves")}
                        | {"lines": rows, "drillable": sum(r["drill"] and r["on"] for r in rows),
                           "learned": sum(r["status"] == "learned" for r in rows),
                           "due": sum(r["status"] in ("due", "new") and r["on"] for r in rows)})
    return {"id": course_id, "title": course["meta"]["title"], "color": course["meta"]["color"], "intro": course["meta"]["intro"],
            "start": course["meta"]["start"], "avoid": course["meta"].get("avoid", []), "chapters": chapters, "totals": totals,
            "your_games": yg["games"], "habits": habits(course, yg), "history": history(db, course_id),
            "plans": course["meta"]["plans"], "maps": {} if pack else maps(course, yg, prog, now, on), "levels": [] if pack else levels.choices(course), "risks": traps.risks() if pack else [], "popular": ordered(course, "popular", on) + [x for x in course["popular"] if x not in on] if course["freq"] else None,
            "freq": {k: course["freq"][k] for k in ("games", "source")} if course["freq"] else None,
            "today": today(db, course, prog, now, order, level), "missed": missed(course, prog, now),
            "drills_done": sum(p["seen"] for k, p in prog.items() if k.startswith(item_id(course_id, "")))}


def _after(board: chess.Board, uci: str) -> chess.Board:
    b = board.copy()
    b.push_uci(uci)
    return b


MAP_BRANCHES = 4    # replies shown one by one on the opening map; the rest go under "other"


def maps(course: dict, yg: dict, prog: dict, now: Optional[int] = None, on: Optional[set[str]] = None) -> dict:
    """Per plan: its starting position and what the opponent plays there, how often, and how much you know."""
    freq = (course["freq"] or {}).get("positions", {})
    out = {}
    for pid, plan in course["meta"]["plans"].items():
        board, text = chess.Board(), []
        for san in plan["map"].split():
            text.append({"san": san, "color": "white" if board.turn else "black", "number": board.fullmove_number})
            last = board.push_san(san)
        k = key(board)
        # a map can stand before the start of the course (1.e4 for the rare defences)
        total = max(freq.get(k, 0), sum(freq.get(key(_after(board, mv["uci"])), 0) for mv in course["nodes"][k]["moves"].values()))
        rows = []
        for san, mv in course["nodes"][k]["moves"].items():
            b = board.copy()
            b.push_uci(mv["uci"])
            lines = list(dict.fromkeys(mv["lines"]))
            # not the tricks: a plan with a choice shows its own lines, the others share theirs
            lines = [x for x in lines if course["lines"][x]["plan"] == pid
                     or (plan["choice"] is None and course["meta"]["plans"][course["lines"][x]["plan"]]["choice"] is None)] or lines
            chapters = [ch for ch in course["chapters"][1:] if ch["id"] in {course["lines"][x]["chapter"] for x in lines}]
            top = max(lines, key=lambda x: course["lines"][x]["games"] or 0)
            title = chapters[0]["title"] if len(chapters) == 1 and len(lines) > 3 else course["lines"][top]["title"]
            rows.append({"san": san, "uci": mv["uci"], "fen": b.fen(), "games": freq.get(key(b), 0), "lines": lines,
                         "title": plan.get("names", {}).get(san, title.split(": ", 1)[-1]),
                         "tip": plan["tips"].get(san, "")})
        rows.sort(key=lambda r: -r["games"])
        for r in rows:
            r["title"] = r["title"][0].upper() + r["title"][1:]
        shown, rest = rows[:MAP_BRANCHES], rows[MAP_BRANCHES:]
        if rest:
            shown.append({"san": None, "uci": None, "replies": [{k: r[k] for k in ("san", "uci", "fen", "games", "lines")} for r in rest],
                          "games": max(0, total - sum(r["games"] for r in shown)),
                          "lines": [x for r in rest for x in r["lines"]], "title": "Everything else",
                          "tip": ", ".join(f"{board.fullmove_number}{'.' if board.turn else '...'}{r['san']}" for r in rest[:4])
                                 + (" and more" if len(rest) > 4 else "")})
        for r in shown:
            r["share"] = round(100 * r["games"] / total, 1) if total else None
            st = [line_status(prog.get(item_id(course["id"], x)), now) for x in r["lines"]
                  if course["lines"][x]["drill"] and (on is None or x in on)]
            r["counts"] = {s: st.count(s) for s in ("new", "due", "learning", "learned")} | {"total": len(st)}
        mine = yg["positions"].get(k, {})
        out[pid] = {"fen": board.fen(), "last": last.uci(), "text": move_text(text), "games": total, "branches": shown,
                    "met": mine.get("games", 0), "met_score": mine.get("score")}
    return out


def today(db, course: dict, prog: dict, now: Optional[int] = None, order: Optional[str] = None,
          level: Optional[int] = None) -> dict:
    """What there is to do today: how many lines are due, the next new ones, and what was drilled since midnight."""
    now = now or int(time.time())
    midnight = int(datetime.combine(datetime.fromtimestamp(now).date(), datetime.min.time()).timestamp())
    prefix = item_id(course["id"], "")
    with db.connect() as c:
        c.executescript(LOG_SCHEMA)
        done = {r["item_id"][len(prefix):]: r["n"] for r in c.execute(
            "SELECT item_id, COUNT(*) AS n FROM course_log WHERE item_id LIKE ? AND ts >= ? GROUP BY item_id",
            (prefix + "%", midnight))}
    on = active(course, prog, level)
    drillable = [lid for lid in ordered(course, order, on) if course["lines"][lid]["drill"]]
    status = {lid: line_status(prog.get(prefix + lid), now) for lid in drillable}
    new = [lid for lid in drillable if status[lid] == "new"]
    learned_today = [lid for lid, n in done.items() if (prog.get(prefix + lid) or {}).get("seen") == n]
    return {"due": sum(s == "due" for s in status.values()), "drilled": sorted(done), "new_done": len(learned_today), "learned": learned_today,
            "new": [{"id": lid, "title": course["lines"][lid]["title"],
                     "chapter": next(ch["title"] for ch in course["chapters"] if lid in ch["lines"])} for lid in new[:2]]}


def missed(course: dict, prog: dict, now: Optional[int] = None, limit: int = 5) -> list[dict]:
    """The lines you got wrong most often and haven't learned since."""
    out = []
    for lid in course["order"]:
        p = prog.get(item_id(course["id"], lid))
        if p and p["seen"] > p["correct"] and p["box"] < 3:
            ln = course["lines"][lid]
            out.append({"id": lid, "title": ln["title"], "text": branch_text(ln["moves"], ln["own"]),
                        "missed": p["seen"] - p["correct"], "seen": p["seen"], "status": line_status(p, now)})
    out.sort(key=lambda r: (-r["missed"], r["seen"]))
    return out[:limit]


def habits(course: dict, yg: dict, limit: int = 8) -> list[dict]:
    """Positions from the course where you usually played something other than the course move."""
    out = []
    for k, s in yg["positions"].items():
        if k == key(chess.Board()):  # another first move is another way to the course, not a slip
            continue
        n = course["nodes"].get(k)
        if not n or chess.Board(n["fen"]).turn != course["me"]:
            continue
        course_moves = {san for san, mv in n["moves"].items()
                        if any(course["lines"][lid]["drill"] for lid in mv["lines"])}
        if not course_moves:
            continue
        other = {san: p for san, p in s["played"].items() if san not in course_moves}
        n_other = sum(p["games"] for p in other.values())
        if n_other < 2:
            continue
        top = max(other.items(), key=lambda kv: kv[1]["games"])
        taught = [lid for lid in course["order"] if course["lines"][lid]["drill"]
                  and any(lid in n["moves"][san]["lines"] for san in course_moves)]
        line_id = min(taught, key=lambda lid: course["lines"][lid]["plan"] != "main")  # the solid way if it has one
        ln = course["lines"][line_id]
        idx = next(i for i, m in enumerate(ln["moves"]) if m["key_before"] == k)
        out.append({"key": k, "line": line_id, "index": idx, "path": move_text(ln["moves"][:idx]),
                    "course_move": ln["moves"][idx]["san"], "you_played": top[0], "times": top[1]["games"],
                    "score": top[1]["score"], "games": s["games"]})
    out.sort(key=lambda h: -h["times"])
    return out[:limit]


def branch_text(moves: list[dict], b: int, context: int = 3) -> str:
    """The last few moves up to where a line becomes its own, e.g. '…4.Bc4 e6 5.Nc3 b6'."""
    start = max(0, b - context)
    if moves[start]["color"] == "black":
        start -= 1              # begin with a move of White: "…2.d4 d5", not "…1...c6 2.d4 d5"
    return ("…" if start else "") + move_text(moves[start:b + 1])


def move_text(moves: list[dict]) -> str:
    out = []
    for i, m in enumerate(moves):
        if m["color"] == "white":
            out.append(f"{m['number']}.{m['san']}")
        elif i == 0:
            out.append(f"{m['number']}...{m['san']}")
        else:
            out.append(m["san"])
    return " ".join(out)


def public_line(db, course_id: str, line_id: str, order: Optional[str] = None, level: Optional[int] = None) -> Optional[dict]:
    course = load(course_id)
    ln = course["lines"].get(line_id)
    if not ln:
        return None
    yg = your_games(db, course_id)
    moves = []
    for m in ln["moves"]:
        before = chess.Board(m["fen_before"])
        ev_before = course["evals"].get(m["key_before"])
        s = yg["positions"].get(m["key_before"])
        mine = None
        if s and m["mine"]:
            mine = {"games": s["games"], "score": s["score"],
                    "played": sorted(({"san": san, "uci": _uci(before, san), **p} for san, p in s["played"].items()),
                                     key=lambda p: -p["games"])[:4]}
        elif s:
            mine = {"games": s["games"], "score": s["score"]}
        moves.append({k: m[k] for k in ("ply", "san", "uci", "color", "number", "fen_before", "fen", "comment",
                                         "auto", "nags", "mine", "eval", "best", "loss")}
                     | {"legal": [mv.uci() for mv in before.legal_moves], "eval_before": ev_before,
                        "best_before": ev_before.get("best") if ev_before else None,
                        "branches": branches(course, m["key_before"], line_id), "your_games": mine})
    progress = training.progress_map(db)
    prog = progress.get(item_id(course_id, line_id))
    on = active(course, progress, level) | {line_id}
    branch = branch_ply(course, ln)
    seq = ordered(course, order, on)
    i = seq.index(line_id)
    chapter = next(ch for ch in course["chapters"] if ch["id"] == ln["chapter"])
    return {"id": line_id, "course": course_id, "title": ln["title"], "summary": ln["summary"],
            "drill": ln["drill"], "chapter": {"id": chapter["id"], "title": chapter["title"]},
            "plan": {"id": ln["plan"], **course["meta"]["plans"][ln["plan"]]},
            "text": branch_text(ln["moves"], ln["trap"]["slip"] if "trap" in ln else ln["own"]),
            "branch": branch, "drill_start": drill_start(ln, branch, course["meta"]["plans"][ln["plan"]]["choice"]), "moves": moves, "progress": prog,
            "status": line_status(prog) if ln["drill"] else "lesson", "trap": ln.get("trap"),
            "prev": seq[i - 1] if i > 0 else None, "next": seq[i + 1] if i + 1 < len(seq) else None,
            "end_fen": ln["moves"][-1]["fen"] if ln["moves"] else chess.STARTING_FEN,
            "end_branches": branches(course, ln["moves"][-1]["key"], line_id) if ln["moves"] else [],
            "history": history(db, course_id, line_id)}


def _uci(board: chess.Board, san: str) -> Optional[str]:
    try:
        return board.parse_san(san).uci()
    except ValueError:
        return None


def branches(course: dict, k: str, current: Optional[str] = None) -> list[dict]:
    """The course moves from a position, each with the line that teaches it (the current line if it does)."""
    n = course["nodes"].get(k)
    if not n:
        return []
    out = []
    for san, mv in n["moves"].items():
        lid = current if current in mv["lines"] else mv["lines"][0]
        out.append({"san": san, "uci": mv["uci"], "line": lid, "title": course["lines"][lid]["title"],
                    "lines": len(mv["lines"]), "current": current in mv["lines"]})
    out.sort(key=lambda b: (not b["current"], -b["lines"]))
    return out


def next_drill(db, course_id: str, chapter: Optional[str] = None, exclude: tuple[str, ...] = (),
               include_new: bool = True, order: Optional[str] = None, level: Optional[int] = None) -> Optional[str]:
    """The next line to drill: due lines first (oldest due first), then new ones in course order or by popularity."""
    course = load(course_id)
    prog = training.progress_map(db)
    now = int(time.time())
    due, new = [], []
    on = active(course, prog, level)
    for lid in ordered(course, order, on):
        ln = course["lines"][lid]
        if not ln["drill"] or lid in exclude or (chapter and ln["chapter"] != chapter):
            continue
        p = prog.get(item_id(course_id, lid))
        if p is None:
            new.append(lid)
        elif p["due"] <= now:
            due.append((p["due"], lid))
    if due:
        return min(due)[1]
    return new[0] if (new and include_new) else None


LOG_SCHEMA = """
CREATE TABLE IF NOT EXISTS course_log (
    item_id TEXT NOT NULL, ts INTEGER NOT NULL, ok INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS course_log_ts ON course_log(ts);
"""


def record(db, course_id: str, line_id: str, ok: bool, now: Optional[int] = None) -> dict:
    if line_id not in load(course_id)["lines"]:
        raise KeyError(line_id)
    now = now or int(time.time())
    with db.connect() as c:
        c.executescript(LOG_SCHEMA)
        c.execute("INSERT INTO course_log(item_id, ts, ok) VALUES(?, ?, ?)", (item_id(course_id, line_id), now, int(ok)))
    return training.record(db, item_id(course_id, line_id), ok, now)


def history(db, course_id: str, line_id: Optional[str] = None, days: int = 30,
            now: Optional[int] = None) -> list[dict]:
    """Drills per day for the last `days` days (oldest first), for the course or one line, in local time."""
    last = datetime.fromtimestamp(now or time.time()).date()
    first = last - timedelta(days=days - 1)
    like = item_id(course_id, line_id) if line_id else item_id(course_id, "") + "%"
    by: dict = {}
    with db.connect() as c:
        c.executescript(LOG_SCHEMA)
        for r in c.execute("SELECT ts, ok FROM course_log WHERE item_id LIKE ? AND ts >= ?",
                           (like, int(datetime.combine(first, datetime.min.time()).timestamp()))):
            n, ok = by.get(d := datetime.fromtimestamp(r["ts"]).date(), (0, 0))
            by[d] = (n + 1, ok + r["ok"])
    days_ = [first + timedelta(days=i) for i in range(days)]
    return [{"day": d.isoformat(), "n": by.get(d, (0, 0))[0], "ok": by.get(d, (0, 0))[1]} for d in days_]
