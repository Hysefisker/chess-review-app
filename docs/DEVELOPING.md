# Developing Chess Review

A local web app: Python with Flask, plain JavaScript without a build step, SQLite, and Stockfish as a separate program. What the labels and numbers mean is in [HOW_IT_WORKS.md](HOW_IT_WORKS.md).

## Set up

You need Python 3.10 or newer and Stockfish (`winget install Stockfish.Stockfish`, `brew install stockfish` or `sudo apt install stockfish`).

```bash
git clone https://github.com/Hysefisker/chess-review-app
cd chess-review-app
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m chessreview serve          # http://127.0.0.1:5000
```

Use another database while you try things, so your own games stay untouched: `python -m chessreview --db try.db serve --port 5001`. `*.db` files are ignored by git.

## Tests

```bash
python -m pytest
```

About half a minute. Tests that need Stockfish, Maia-2 or Leela are skipped when it isn't installed, so check the summary for "skipped". No test uses the internet. Test players are called `alice` and `bob`: never commit real names or real people's games.

## Where things are

| File | Job |
|---|---|
| `cli.py`, `__main__.py` | the commands |
| `web.py` | the pages, the JSON API, the analysis queue (`Analyzer`), the exercises (`Trainer`) |
| `security.py` | refuses requests that other websites make to the app |
| `db.py` | the SQLite database: games, reviews, settings |
| `chesscom.py`, `lichess.py`, `pgnfile.py` | getting games |
| `engine.py`, `getengine.py` | finding, opening and downloading Stockfish |
| `update.py`, `download.py` | looking for and installing a new version |
| `review.py` | the analysis of one game: labels, refutations, accuracy |
| `tactics.py`, `positional.py` | forks, pins, ... and king safety, pawns, ... on Stockfish's lines |
| `modes.py` | Standard and Blitz, course moves |
| `story.py` | turning points and the one-sentence story of a game |
| `patterns.py` | the Progress page: you against your opponents |
| `training.py`, `lessons.py`, `daily.py` | exercises, lessons, today's plan |
| `course.py`, `levels.py`, `explore.py` | opening courses, how much to learn, playing on freely |
| `human.py`, `leela.py` | the optional Maia-2 and lc0 |
| `templates/`, `static/` | one template, script and style file per page |

The pages share `base.html` (menu, settings), `shell.css` (colours, type, buttons) and `shell.js` (`api()`, the `Board` class, themes, settings). Each page's own script is loaded after it.

### How a game is analysed

1. `Analyzer.enqueue()` puts the game in a priority queue. A game you ask for goes before those of "Analyse them all".
2. A worker opens Stockfish and calls `review.analyze_game()`: every position once, top 3 lines. The result is one JSON document in the `reviews` table.
3. If installed, a separate thread adds Maia-2 (`review["human"]`) and Leela.
4. When a page asks for the game, `modes.derive()` adds tactics, positional facts and the mode. This is **not stored**: change a rule and every game shows it at once, without a new analysis.

Things calculated from many games are cached per game with a version: `patterns.VERSION`, `training.VERSION`, `story.VERSION`. **Raise the number when you change what is calculated**, otherwise people keep their old results.

### Things that are easy to get wrong

- Every request that isn't a GET needs the header `X-Chess-Review: 1` (`api()` in `shell.js` adds it). Without it the app refuses the request.
- python-chess must stay below 2.0: 2.0 removed something `/board.svg` needs.
- Deep searches without a time limit can take hours in some endgames. Keep `MAX_SECONDS`.
- Python waits for running engines when it exits. Open them with `open_engine` or `open_shared`, or Ctrl+C hangs.
- Process pools use "spawn": forking from a server thread can hang on Linux.
- On Windows, start the app with `python -m chessreview`, not with pip's `chess-review.exe`. That small program isn't signed, and Smart App Control may block it.
- Maia-2 slows down badly on a busy processor, so it gets 2 threads while engines run.

## Opening courses

A course is two files in `chessreview/courses/`:

- `<id>.json`: title, colour, order, plans, basics and chapters. The fields are explained at the top of `course.py`; copy a small course to begin.
- `<id>.pgn`: one PGN game per line, so any chess program opens it. The headers `Chapter`, `Id`, `Line` and, if needed, `Drill` and `Plan` are described in `course.py`. Never change an `Id` later: people's progress is stored under it.

Two more files are made by tools:

```bash
python tools/build_course.py <id>                       # Stockfish's view of every position: <id>.evals.json
pip install zstandard
python tools/course_freq.py <id> 2026-10 2026-11        # how often each position is played: <id>.freq.json
```

`build_course.py` also reports positions where two lines want a different move from you (a drill needs one answer) and moves of yours that lose too much. `course_freq.py` reads the start of each month's Lichess file for `--minutes` minutes. It overwrites the old counts, so don't run it with `all` for a small sample. Then run `python -m pytest tests/test_course.py tests/test_courses.py`.

A note or a mark (!, ?) belongs to a move in a position. Write it once; all lines of the course with the same move show it. The importance of lines (Must know, Solid) is calculated in `levels.py`, never written by hand.

Write notes in your own words. Don't copy from books, sites or other courses.

## Traps

A collection in `chessreview/traps/` has the same two files as a course; the fields are explained at the top of `traps.py`. There is one game per trap, and nothing about its risk is written by hand: `traps.py` finds the mistake, the risk and the gain from Stockfish's scores.

```bash
python tools/check_traps.py <pack>                      # analyses new positions (<pack>.evals.json) and says what is wrong
python tools/find_traps.py count big.pickle 2026-10     # counts the openings in Lichess' games (needs zstandard)
python tools/find_traps.py search big.pickle found.json # popular moves that lose: ideas for new traps
python tools/check_traps.py all --freq big.pickle       # how many fall for each trap: <pack>.freq.json
```

Then run `python -m pytest tests/test_traps.py`.

## Optional: Maia-2 and Leela

- **Maia-2:** `pip install -e ".[human]"` (about 1.5 GB because of PyTorch). Its two models, about 280 MB each, are downloaded on first use to `.chess-review/maia2_models` in your home folder. Then run `python -m chessreview human` for games you already analysed.
- **Leela:** put [lc0](https://github.com/LeelaChessZero/lc0/releases) in `.chess-review/lc0/bin` and a [network](https://lczero.org/play/networks/bestnets/) (`*.pb.gz`) in `.chess-review/lc0`; the largest one is used. It is only practical with a graphics card. Then run `python -m chessreview leela`.

The normal download doesn't have these, and everything else works without them.

## Making a release

1. Set the version in `chessreview/__init__.py` and `pyproject.toml` (they must be the same) and describe it in `CHANGELOG.md`.
2. Write `packaging/NOTES.md`: what is new, in plain words for players. The app shows it with an update, and it begins the release page.
3. Run all tests, and try a fresh start with an empty database.
4. Look for private things: put your own name and user names in `.private-words` (one per line, ignored by git), then `python tools/make_public.py --check`.
5. Commit and push, wait until the checks on GitHub are green, then click **Actions > Release > Run workflow** (or push a tag with the version, like `v1.0.0`). `.github/workflows/release.yml` tests everything again, builds the downloads and publishes the release. If a test fails, nothing is published.
6. Install it on a clean computer the way the README says.

`python packaging/build.py` (Python 3.13) builds the same downloads in `dist/` to look at them first. The top of that file says what each one is for.

`python tools/make_public.py FOLDER` makes a copy of the last commit without its history, by a neutral author, in a new git repository. It never pushes. Use it when the old history must not be published.
