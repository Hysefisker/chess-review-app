"""Asks the real Chess.com and Lichess for a few games of a well-known public account (CI runs this)."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from chessreview import chesscom, lichess, pgnfile  # noqa: E402

failed = False
for site, module, name in (("Lichess", lichess, "thibault"), ("Chess.com", chesscom, "erik")):
    try:
        games = next((b for b in module.batches(name, 12) if b), [])
        assert games, "no games"
        g = games[0]
        assert g["user_color"] in ("white", "black") and g["end_time"] and g["time_class"] and g["url"], {**g, "pgn": "..."}
        assert "[%clk" in g["pgn"], "no clock times"
        assert pgnfile.read_pgn_games(g["pgn"]), "the PGN can't be read"
        print(f"{site}: ok, {len(games)} games in the first batch,", {k: g[k] for k in ("time_class", "result", "termination")})
        try:
            list(module.batches("no-such-player-zz9zz", 1))
            raise AssertionError("an unknown name gave no error")
        except chesscom.FetchError as e:
            print(f"{site}: unknown name ->", e)
    except Exception as e:  # noqa: BLE001  show both sites, whatever happens to the first
        failed = True
        print(f"::warning::{site}: {type(e).__name__}: {e}")
sys.exit(failed)
