# How Chess Review works

This is the long version, for people who want to know where a label or a number comes from. You don't need it to use the app.

- [Judging moves](#judging-moves)
- [Tactics and positional facts](#tactics-and-positional-facts)
- [Standard and Blitz](#standard-and-blitz)
- [The human view (Maia-2, optional)](#the-human-view-maia-2-optional)
- [Intuition and calculation (Leela, optional)](#intuition-and-calculation-leela-optional)
- [Progress: patterns across your games](#progress-patterns-across-your-games)
- [Practice](#practice)
- [Openings](#openings)
- [Traps](#traps)
- [Engine settings and speed](#engine-settings-and-speed)
- [Command line](#command-line)
- [Settings from outside](#settings-from-outside)

## Judging moves

Stockfish looks at each position once and gives its top 3 lines. Its score becomes a winning chance (with Lichess' formula), and the cost of a move is how much of *your* winning chance it gives away.

| Label | Winning chances lost |
|---|---|
| Excellent | under 2% |
| Good | under 5% |
| Inaccuracy | under 10% |
| Mistake | under 20% |
| Blunder | 20% or more |

- **Best** is Stockfish's first choice. **Only move**: you played it, and the second best move loses 15% or more. **Forced**: there was only one legal move.
- Allowing or missing a forced mate is a blunder, unless you were already lost or still win anyway (as on Lichess).
- **Turning points** are your moves that cost 15 or more points of winning chances, at most five per game. A game without any uses 10 points.
- For every move that is not the best you also see **the refutation**: the opponent's strongest reply line, which you can step through.
- Remarks about material come from the first 6 to 10 half-moves of the engine lines, are measured only when no exchange is going on, and are left out when they contradict the engine's own score.
- Accuracy uses the Lichess formula, so it won't exactly match Chess.com's. When Chess.com has its own number for a game, you see that too.
- A move that one of your opening courses teaches is labelled **Course**, never a mistake: a gambit gives something up on purpose. It doesn't count in turning points, Practice or Progress.

Lines can differ a little between two runs, because Stockfish reuses what it remembers. The remarks always describe the lines shown.

## Tactics and positional facts

These are found by ordinary code that looks at the board and at Stockfish's lines. No language model writes about your games.

**Tactics**
- *What your move allowed*, in the refutation: a piece left hanging (also one that was already hanging and that your move didn't save), forks, pins, skewers, discovered attacks, mate threats, back-rank threats, trapped pieces, sacrifices, free material.
- *What you missed*, in the best line, and *what you found*, on your best and only moves.
- "Wins material" is only said when the material count along the line agrees. Recaptures, fair trades, pinned pawns, skewers that win nothing, and pieces that the best line gives up too are left out.
- A **sacrifice** is a move whose piece is taken back for at least 2 points less, where the material doesn't come straight back on the next move. A **trapped piece** has no safe square and is really won in the line.

**Positional facts**, for a bad move without a tactic: the app compares the board a few moves into the refutation with the board a few moves into the best line.
- **King safety:** fewer pawns in front of the king, an open file next to it with an enemy rook or queen on it, the right to castle given up.
- **King attack:** 3 or more enemy pieces aim at the king or the squares around it. This one is also shown next to a tactic.
- **Pawns:** doubled or isolated pawns, an enemy passed pawn (far advanced or in an endgame).
- **Development** (moves 5 to 15): minor pieces still at home.
- **Activity:** your pieces have at least 8 fewer moves, and at most 75% of what they could have had.

## Standard and Blitz

The same analysis, judged for the time control. Switch under **More** in a game. Bullet and blitz games open in Blitz, others in Standard.

- **Standard:** Stockfish's verdicts as they are.
- **Blitz:** a mistake or inaccuracy that only hurts in the long run counts one level less: no mate, no tactic, no attack on the king, no material lost in the next 5 moves, and a drop of under 3 pawns. **Blunders are never softened**, and the original label stays visible. Mistakes also say when you had under 15 seconds left or played in under 0.3 seconds.
- With Maia-2 there is also a **practical move**: one within 3% of the best that at least 15% of players at your rating find, and at least twice as many as find the engine's move.

The mode is applied when a game is shown, so switching needs no new analysis.

## The human view (Maia-2, optional)

Stockfish says what is best. [Maia-2](https://github.com/CSSLab/maia2) predicts what a person *of a given rating* plays. It is not part of the normal installation, because it needs about 1.5 GB (PyTorch); see [DEVELOPING.md](DEVELOPING.md#optional-maia-2-and-leela). With it you see for every move:

- What players at that rating play here, and a rating picker from under 1100 to 2000+. Maia-2 treats everyone below 1100 as one group, and everyone from 2000 up as another.
- For mistakes: how often players at your rating find a *good* move (one of Stockfish's top 3 that loses under 5% against the best), and from which rating most of them do.
- **Easy miss:** at least half find a good move. **Hard to find:** under 10% do. **Natural mistake:** at least 25% would play the same. **Unusual mistake:** under 2% would. **Strong find:** you found an only move that most players miss.

It uses Maia-2's blitz model for bullet and blitz and the rapid model for the rest. A player without a rating is taken as 1500, and the remark says so.

## Intuition and calculation (Leela, optional)

The neural network of [Leela Chess Zero](https://lczero.org) gives every move a chance *before any search*: a very strong player's intuition. For your mistakes the app also lets Leela search with 1, 16, 128 and 1,024 positions and notes when it first picks a good move.

- **Lapse:** most players at your rating find a good move, and so does the strong instinct. Attention or time, not knowledge. (Needs Maia-2 too.)
- **Pattern to learn:** a strong player sees it at a glance (40% or more, or the first choice), most players at your rating don't. Puzzles build this.
- **Calculation:** even the strong instinct misses it.
- **Trap**, on top of these: your move is Leela's own first instinct (or gets 25% or more), or the network likes the position after it 20 or more points better than Stockfish does.

## Progress: patterns across your games

Every number for you stands next to the same number for your opponents in the same games. They have about your rating and the same time control, so they are the fair comparison. "More blunders under 15 seconds" is only your problem if it is worse for you than for them.

- **Findings** are only stated when the difference is clear: a z-test with |z| of 2.5 or more, and at least 150 moves on each side (10 games for an opening). With about 60 comparisons, a lower bar would let a few chance differences through.
- **Phases:** the opening is moves 1 to 12. An endgame has no queens, and at most a rook and a minor piece for each side.
- **Clearly winning** means winning chances of 85% or more.

The facts per game are kept in the database and are rebuilt by themselves when a game is analysed again or a rule changes.

## Practice

All exercises come from positions in your own analysed games.

- **Tactics:** positions where one move is clearly best (15 or more points ahead of the second) and the idea has a name, or a mate in 1 to 3. Your own misses come first.
- **Blunder check:** positions where your move left something hanging or allowed a tactic. Any safe, good move counts.
- **Openings:** positions from your first 12 moves that you reached at least twice, where your usual move costs winning chances.
- **Lessons:** for each theme what it is, how to spot it, and examples from your games.

A move counts as right when Stockfish's stored lines call it good. Other moves are checked with a short search, and may lose up to 5 points against the expected move. A right answer comes back after 1, 3, 7, 21 and 60 days, a wrong one in the same session.

## Openings

Fourteen courses. Every line has a lesson with a note on each move and a drill in which you play your side from memory.

| As White, after 1.e4 | Against | Lines | Share* |
|---|---|---|---|
| 1. Ruy Lopez | 1...e5 2.Nf3 Nc6 | 124 | 30% |
| 2. When Black dodges the Ruy Lopez | Philidor, Petrov, Stafford and others | 67 | 17% |
| 3. Against the Sicilian | 1...c5 | 106 | 14% |
| 4. French and Caro-Kann | 1...e6, 1...c6 | 81 | 17% |
| 5. Scandinavian, Pirc and the rest | everything else | 87 | 22% |
| Extra: Tennison Gambit | 1...d5 | 105 | (10%) |
| Extra: Ponziani | 1...e5 2.Nf3 Nc6 | 81 | (30%) |

| As Black | Against | Lines | Share* |
|---|---|---|---|
| 1. Caro-Kann | 1.e4 c6 2.d4 | 145 | 26% |
| 2. Caro-Kann without 2.d4 | 1.e4 c6 and anything else | 93 | 37% |
| 3. London and quiet systems | 1.d4 d5 without 2.c4 | 87 | 17% |
| 4. The Slav | 1.d4 d5 2.c4 c6 | 78 | 8% |
| 5. English, Réti and the rest | every other first move | 110 | 12% |
| Extra: Owen Defence | 1.e4 or 1.d4, answered by 1...b6 | 90 | |
| Extra: Against the Ponziani | 1.e4 e5 2.Nf3 Nc6 3.c3 | 56 | |

\* Of games with 1.e4 for White, of all games for Black: about 720,000 and 750,000 rated Lichess games from 2026 without bullet, players rated 900 to 1900.

**Why these moves.** Ideas repeat between the parts (Bb5 in parts 1 and 3, a pawn on e5 in part 4; ...d5 and an early bishop in all parts for Black), and side lines need little theory. Stockfish finds all of them playable, but they are not always its first choice. The extras are for fun. The Tennison and the Owen Defence are objectively a bit worse: Stockfish gives White roughly +0.6 to +0.9 against the Owen Defence. The Ponziani is sound, and its course often picks the move that sets a trap over the best one.

**How much to learn.** *Must know* has 8 to 12 lines per course, *Solid* about 35 in all, *Everything* the rest. Nobody marks lines by hand. From real games the app works out how likely you are to reach each position if you play the course moves. A move that punishes a mistake counts three times. Lines are then picked one by one, by what each adds to the ones already picked. "You know your 4th move in 63% of games" is calculated from the same games. Lines you have begun keep coming back, whatever the level.

**How often a line is played** is counted in rated games of all ratings from Lichess' open database (`courses/<course>.freq.json`).

**Drills.** A line counts as learned only without mistakes or hints. A move within 0.3 pawns of the course move isn't counted as a mistake. When you go wrong you see Stockfish's best answer, what it costs, and how often you played that move in your own games.

**Course check.** For a game that reaches a course, the review shows where you or your opponent left it, what the course plays there and why. If a game fits several courses, the one it follows longest counts.

The notes were written with the help of AI and checked with Stockfish and against real games. If you find a mistake in one, please report it.

## Traps

A trap is a natural move by the opponent that loses. There are 1,482, in 24 collections: one for each opening and colour. About 250 of them are lines of the courses; the rest are only here. The traps come from three places: 5.2 million Lichess games, searched for popular moves that lose; known traps; and lines tried out with Stockfish.

**The order** is from the safest to the riskiest. For each trap the app looks at every move you make up to the opponent's mistake, and takes the lowest score you could be left with if they answer perfectly each time:

| Group | Your score if they never go wrong | Traps |
|---|---|---|
| Safe | −0.5 or better | 981 |
| Small risk | −0.5 to −1.2 | 379 |
| Risky | −1.2 to −2.5 | 112 |
| Gamble | below −2.5 | 10 |

Scores are in pawns, from your side. They come from a search of 0.6 seconds or more per position, so traps close to a limit could also be in the next group.

**"Fall for it"** is the share of players who made the mistake, of all who had the position in those games. With fewer than 20 games the app says that it is rare. Players in your games may be stronger or weaker.

**Drills** begin with the move that sets the trap. If you play a move that sets another trap from the same position, it isn't counted as a mistake.

## Engine settings and speed

- A game you open and analyse on its own gets depth 18. **Analyse them all** uses depth 16 and works on several games at once, one Stockfish thread each, on three quarters of your processor's threads.
- Why 16: on 12 blitz games (658 positions) compared with depth 22:

  | Depth | Mistakes found (of 102) | of those that cost 15+ points (57) | False alarms | Time per position |
  |---|---|---|---|---|
  | 14 | 93 | 56 | 16 | 0.24 s |
  | 16 | 93 | 57 | 11 | 0.60 s |
  | 18 | 97 | 57 | 6 | 1.33 s |

- A position may take at most 10 seconds. A few endgame positions would otherwise take minutes, or even hours. About one position per game is cut short this way.
- The first 12 moves are remembered while the app runs, so an opening that repeats is analysed once.

## Command line

Everything in the app also works from a terminal. In the folder of the project, in its Python environment: `python -m chessreview COMMAND`.

```bash
python -m chessreview fetch NAME                   # the last 3 months from Chess.com (--months 12, --all)
python -m chessreview import-pgn games.pgn --username NAME
python -m chessreview serve                        # http://127.0.0.1:5000 (--port, --workers, --depth, --bulk-depth)
python -m chessreview analyze                      # all games not analysed yet (--limit 20, --workers 4, --max-time 10)
python -m chessreview analyze GAME_ID --depth 22   # one game again, deeper
python -m chessreview show GAME_ID                 # your mistakes as text (--mode blitz)
python -m chessreview patterns                     # patterns in your blitz games (--time-class rapid, --last 100)
python -m chessreview human                        # add Maia-2 to games analysed without it
python -m chessreview leela                        # the same for Leela
```

`--db FILE` and `--engine FILE` go before the command.

**Keys in a game:** left and right arrow step, Home and End jump, **n** and **p** go to your next and previous mistake, **f** turns the board, **Esc** leaves a line.

## Settings from outside

| Environment variable | What it does |
|---|---|
| `CHESS_REVIEW_HOME` | for an installed copy: another folder for its data than `.chess-review` in your home folder |
| `CHESS_REVIEW_DB` | the database file (normally `.chess-review/review.db` in your home folder) |
| `CHESS_REVIEW_STOCKFISH` | the Stockfish program to use |
| `CHESS_REVIEW_NO_UPDATE_CHECK=1` | don't look on GitHub for a newer version once a day |
| `CHESS_REVIEW_USER_AGENT` | how the app introduces itself to Chess.com and Lichess |
| `CHESS_REVIEW_MODELS` | folder for Maia-2's models |
| `CHESS_REVIEW_LC0`, `CHESS_REVIEW_LC0_WEIGHTS`, `CHESS_REVIEW_LC0_BACKEND`, `CHESS_REVIEW_LC0_DIR` | the lc0 program, its network, its backend, and the folder where both are looked for |
