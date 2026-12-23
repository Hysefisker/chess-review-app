# What Chess Review is built on

Chess Review itself is free software under the [GNU General Public License, version 3 or later](LICENSE). It uses, or comes with, the work of others. Thank you to all of them.

Checked at the source in December 2026.

## Always part of the app

| What | Used for | Licence |
|---|---|---|
| [python-chess](https://github.com/niklasf/python-chess) (`chess` 1.x) | rules, PGN files, talking to engines | GPL-3.0-or-later |
| Chess pieces by [Colin M.L. Burnett](https://en.wikipedia.org/wiki/User:Cburnett) (Cburnett), as included in python-chess | the pieces on the board | GPL-2.0-or-later |
| [Flask](https://github.com/pallets/flask) | the local web server | BSD-3-Clause |
| [Werkzeug](https://github.com/pallets/werkzeug), [Jinja](https://github.com/pallets/jinja), [Click](https://github.com/pallets/click), [ItsDangerous](https://github.com/pallets/itsdangerous), [MarkupSafe](https://github.com/pallets/markupsafe) | needed by Flask | BSD-3-Clause |
| [Blinker](https://github.com/pallets-eco/blinker) | needed by Flask | MIT |
| [Colorama](https://github.com/tartley/colorama) (Windows only) | needed by Click | BSD-3-Clause |
| [Bricolage Grotesque](https://github.com/ateliertriay/bricolage) | headings | SIL Open Font License 1.1 ([text](chessreview/static/fonts/OFL-bricolagegrotesque.txt)) |
| [Figtree](https://github.com/erikdkennedy/figtree) | all other text | SIL Open Font License 1.1 ([text](chessreview/static/fonts/OFL-figtree.txt)) |

The font files are the web versions, split into character ranges.

## The app icon

Drawn by `tools/make_icon.py`. The knight is the character U+265E of [GNU FreeSerif](https://www.gnu.org/software/freefont/) (GPL-3.0-or-later, with the exception that allows using its characters in documents).

## Stockfish

The analysis is done by [Stockfish](https://stockfishchess.org), a separate program under the GPL-3.0 that the app starts and talks to. Stockfish's authors have nothing to do with this app.

If your copy of Chess Review came with Stockfish or downloaded it, it is the unchanged official program from [github.com/official-stockfish/Stockfish/releases](https://github.com/official-stockfish/Stockfish/releases). **Its source code** is on the same page: choose the release with the same version (`sf_19` for Chess Review 1.0.0) and download "Source code". The licence text is [LICENSE](LICENSE), which is the same licence, and also in Stockfish's own `Copying.txt`. Stockfish's neural networks were trained on [data of the Leela Chess Zero project](https://storage.lczero.org/files/training_data), which is under the [Open Database License](https://opendatacommons.org/licenses/odbl/odbl-10.txt).

## Python

Python is under the [Python Software Foundation License](https://docs.python.org/3/license.html). That page also names the licences of the libraries inside Python, such as OpenSSL and SQLite.

- **Windows:** the download contains the Python Software Foundation's own files, from [its package on nuget.org](https://www.nuget.org/packages/python). Parts the app doesn't need are left out, and the standard library is stored as bytecode to start faster. `Chess Review.exe` is Python's `pythonw.exe` under another name; its content and its signature are unchanged. The licence is in `python\LICENSE.txt`.
- **Mac and Linux:** the installer downloads a ready-made Python from [python-build-standalone](https://github.com/astral-sh/python-build-standalone). That project itself is under the Mozilla Public License 2.0.

## How often opening lines are played

The numbers in `chessreview/courses/*.freq.json` and the shares in the course list were counted by this project from the [Lichess open database](https://database.lichess.org) of rated games, which Lichess gives away under [CC0](https://creativecommons.org/publicdomain/zero/1.0/) (no rights reserved). Only counts are stored, no games and no names.

The opening lines and their notes were made for this project and are under the same licence as the app. The evaluations in `*.evals.json` were calculated with Stockfish.

## Optional, not included

You only have these if you install them yourself.

| What | Used for | Licence |
|---|---|---|
| [Maia-2](https://github.com/CSSLab/maia2), code and models | what players of a rating would play | MIT |
| [PyTorch](https://github.com/pytorch/pytorch) | needed by Maia-2 | BSD-3-Clause and others |
| [lc0](https://github.com/LeelaChessZero/lc0) | the engine of Leela Chess Zero | GPL-3.0-or-later |
| [A network for lc0](https://lczero.org/play/networks/bestnets/) | Leela's intuition | see the page of the network you choose |

For developers: [pytest](https://github.com/pytest-dev/pytest) (MIT), [Pillow](https://github.com/python-pillow/Pillow) (MIT-CMU) for drawing the icon, and [python-zstandard](https://github.com/indygreg/python-zstandard) (BSD-3-Clause) for reading Lichess' files.

## Not affiliated

Chess Review is an independent project. It is not made, supported or approved by Chess.com, Lichess, Stockfish, Leela Chess Zero or the authors of Maia. It gets games from the public interfaces of [Chess.com](https://www.chess.com/news/view/published-data-api) and [Lichess](https://lichess.org/api). The names belong to their owners.
