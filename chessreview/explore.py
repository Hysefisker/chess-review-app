"""Leaving the course: any move from any position, with Stockfish's view of it.

Used by the Openings page for three things: the Explore mode (try a move, see the best lines), playing on against
Stockfish at a chosen strength, and explaining in a drill why a move isn't the course move.
"""
from __future__ import annotations

import io
import threading
from typing import Optional

import chess
import chess.engine
import chess.pgn

from .course import describe, move_text
from .engine import ENGINE_ERRORS, explain, open_shared

THINK = 0.7          # seconds per analysis
FINE = 0.3           # a move this close to the course move (in pawns) is not a mistake
MATE = 100.0


class Explorer:
    """One Stockfish for the Openings page, started when first needed and restarted if it dies."""

    def __init__(self, engine_path: Optional[str] = None):
        self.engine_path = engine_path
        self.lock = threading.Lock()
        self._engine: Optional[chess.engine.SimpleEngine] = None

    def _run(self, job):
        with self.lock:
            for attempt in (1, 2):
                if self._engine is None:
                    self._engine = open_shared(self.engine_path)   # EngineProblem: not installed, or blocked
                try:
                    return job(self._engine)
                except ENGINE_ERRORS as e:   # it died, or no longer answers
                    self._engine.close()
                    self._engine = None
                    if attempt == 2:
                        raise explain(e) from e

    def use(self, path: str) -> None:
        """Another Stockfish from now on (one was installed while the app runs)."""
        with self.lock:
            if self._engine is not None:
                self._engine.close()
            self.engine_path, self._engine = path, None

    def analyse(self, board: chess.Board, lines: int = 3, think: float = THINK) -> dict:
        """The best lines from a position, best first."""
        if board.is_game_over():
            return {"depth": 0, "lines": []}
        infos = self._run(lambda e: e.analyse(board, chess.engine.Limit(time=think), multipv=lines))
        return {"depth": infos[0].get("depth"), "lines": [_line(board, i) for i in infos if i.get("pv")]}

    def reply(self, board: chess.Board, elo: Optional[int] = None) -> chess.Move:
        """Stockfish's move, at full strength or limited to about `elo`."""
        def job(e):
            options = {}
            if elo and "UCI_Elo" in e.options:
                o = e.options["UCI_Elo"]
                options = {"UCI_LimitStrength": True, "UCI_Elo": max(o.min, min(o.max, elo))}
            return e.play(board, chess.engine.Limit(time=0.4), options=options).move
        return self._run(job)

    def why(self, board: chess.Board, move: chess.Move, expected: chess.Move, think: float = 1.0) -> dict:
        """What is wrong (or not) with `move` where the course plays `expected`; both from one search.

        The answer never names the course move: the drill is still waiting for it."""
        infos = self._run(lambda e: e.analyse(board, chess.engine.Limit(time=think), multipv=2,
                                              root_moves=[move, expected]))
        by = {i["pv"][0]: i for i in infos if i.get("pv")}
        mine, best = by[move], by[expected]
        side = 1 if board.turn == chess.WHITE else -1
        loss = side * (_pawns(best["score"]) - _pawns(mine["score"]))
        out = {"san": board.san(move), "eval": _eval(mine["score"]), "loss": round(max(0.0, loss), 2),
               "fine": loss <= FINE, "reply": None}
        after = board.copy(stack=False)
        after.push(move)
        pv = mine["pv"][1:]
        if pv:
            out["reply"] = {"san": after.san(pv[0]), "uci": pv[0].uci(), "number": after.fullmove_number,
                            "color": "white" if after.turn else "black", "text": describe(after, pv[0], move if board.is_capture(move) else None),
                            "line": pv_text(after, pv[:5])}
        return out


def _pawns(score: chess.engine.PovScore) -> float:
    s = score.white()
    if s.is_mate():
        return MATE if s.score(mate_score=100000) > 0 else -MATE
    return s.score() / 100


def _eval(score: chess.engine.PovScore) -> dict:
    s = score.white()
    return {"cp": s.score(), "mate": s.mate()}


def pv_text(board: chess.Board, pv: list[chess.Move]) -> str:
    b, moves = board.copy(stack=False), []
    for mv in pv:
        moves.append({"color": "white" if b.turn else "black", "number": b.fullmove_number, "san": b.san(mv)})
        b.push(mv)
    return move_text(moves)


def _line(board: chess.Board, info: dict) -> dict:
    pv = info["pv"]
    return {"uci": pv[0].uci(), "san": board.san(pv[0]), "eval": _eval(info["score"]), "text": pv_text(board, pv[:6])}


def position(board: chess.Board) -> dict:
    out = {"fen": board.fen(), "legal": [m.uci() for m in board.legal_moves], "check": board.is_check(), "over": None}
    o = board.outcome(claim_draw=False)
    if o:
        out["over"] = {"result": o.result(), "why": o.termination.name.replace("_", " ").lower()}
    return out


def game_moves(pgn: str) -> list[chess.Move]:
    """The moves of a normal game from the start position (none if it began from another position)."""
    game = chess.pgn.read_game(io.StringIO(pgn))
    return list(game.mainline_moves()) if game and game.board().fen() == chess.STARTING_FEN else []


def play_moves(board: chess.Board, moves: list[str]) -> list[dict]:
    """The position after each move, with the move's name and a short description. Raises ValueError if illegal."""
    out, prev, board = [], None, board.copy(stack=False)
    for uci in moves:
        mv = chess.Move.from_uci(uci)
        if mv not in board.legal_moves:
            raise ValueError(f"illegal move {uci}")
        capture = board.is_capture(mv)
        info = {"uci": uci, "san": board.san(mv), "number": board.fullmove_number,
                "color": "white" if board.turn else "black", "auto": describe(board, mv, prev)}
        board.push(mv)
        out.append(info | position(board))
        prev = mv if capture else None
    return out
