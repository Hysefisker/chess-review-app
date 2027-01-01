# Chess Review

**See in plain words which moves decided your games, and practise exactly those.** Free, without an account, on your own computer.

![A game in Chess Review: the turning point on the board, what went wrong, and what was better](docs/img/review.png)

## Get it

### Windows

1. Press the **Windows key**, type **PowerShell** and press **Enter**.
2. Copy this line, paste it with a right-click, and press **Enter**:

   ```powershell
   irm https://github.com/Hysefisker/chess-review-app/releases/latest/download/install.ps1 | iex
   ```

It downloads about 100 MB, puts **Chess Review** on your desktop and opens it in your browser. After that you never need PowerShell again. You don't need to be an administrator, and nothing else has to be installed.

*Another way:* download [ChessReview-windows.zip](https://github.com/Hysefisker/chess-review-app/releases/latest/download/ChessReview-windows.zip), right-click it, choose **Extract All**, and double-click **Chess Review** in the new folder. Windows may be stricter with this way; if it stops you, use the line above.

### Mac and Linux

1. Open **Terminal**. On a Mac: press **Cmd + Space**, type **Terminal** and press **Enter**.
2. Copy this line, paste it and press **Enter**:

   ```sh
   curl -fsSL https://github.com/Hysefisker/chess-review-app/releases/latest/download/install.sh | sh
   ```

It asks for no password and opens the app in your browser when it is done. Next time, **Chess Review** is in the Applications folder of your home folder (Mac) or in your applications menu (Linux).

### First start

Type your Chess.com or Lichess name. There is no password: your games there are public. You can also open a PGN file. The app then analyses your newest games, and you can start reading as soon as the first one is done, in about a minute.

## What you can do

- **Games:** every game in one sentence, with the moment it turned and your winning chances as a curve.
- **Review:** up to five turning points per game. What went wrong, what was better, and a board to try it yourself.
- **Practice:** exercises from your own games: tactics you missed, pieces you left hanging, openings that go wrong. What you get wrong comes back sooner.
- **Progress:** what costs you the most games, compared with your opponents in the same games.
- **Openings:** fourteen courses for White and Black, with 1,310 lines. Start with the few you need most.
- **Traps:** 1,482 opening traps for both colours, in one list from the safest to the riskiest. Each shows what it wins, how many players fall for it, and where you stand if they see it.

![Openings: a level for how much you want to learn, and a course for each answer](docs/img/openings.png)

![Traps: every trap with what it wins, how many fall for it and the risk](docs/img/traps.png)

| Today | Progress |
|---|---|
| ![Today: one position to solve and a small plan for the day](docs/img/today.png) | ![Progress: what your mistakes allow, compared with your opponents](docs/img/progress.png) |

## Privacy

Your games stay on your computer. There are no ads, no tracking and no account. The app uses the internet only for this:

- **Chess.com or Lichess**, when you get games: it sends the player name you typed.
- **GitHub**, to look for a new version of the app (once a day), and to download Stockfish, the chess engine, if you don't have it. To turn off the look for new versions, set the environment variable `CHESS_REVIEW_NO_UPDATE_CHECK=1`.

## If something doesn't work

- **Windows blocks something.** Leave your protection on: it does its job. If you used the zip, try the PowerShell line instead. If it still happens, [tell us](https://github.com/Hysefisker/chess-review-app/issues/new/choose) what the message says.
- **No games found.** Check the spelling of your name and whether you chose the right site. On Chess.com, new games can take a few hours to appear.
- **The page doesn't open.** Click **Chess Review** again: it opens the page of the app that is already running. If another program uses its usual address ("port"), it takes the next free one by itself. When it can't start, a page opens that says what to do, with a text to copy for us.
- **The computer gets slow or loud.** Analysing takes a lot of computing power, and a few hundred games take hours. You can stop at any time with **Settings > Quit Chess Review** (closing the page is not enough): finished games are saved, and you can go on with the rest later.
- **Anything else:** [open an issue](https://github.com/Hysefisker/chess-review-app/issues/new/choose). It is public, so leave out private things.

## Update, back up, remove

- **Update:** the app tells you when there is a new version; click **Update**, then **Update now**. Running the line from "Get it" again also works. Your games and your progress stay.
- **Your data** is one file: `.chess-review\review.db` in your user folder (on Mac and Linux `~/.chess-review/review.db`). Copy that file to make a backup.
- **Remove:**
  - Windows: **Settings > Apps > Installed apps > Chess Review > Uninstall**. If you used the zip, close the app and delete the folder.
  - Mac and Linux: `sh ~/.local/share/chess-review/uninstall.sh`
  - It asks whether to delete your games too. If you don't, they are still there when you come back.

## More

- [How it works](docs/HOW_IT_WORKS.md): what the labels and numbers mean, and the command line
- [What is new](CHANGELOG.md)
- [Helping out](CONTRIBUTING.md), [developing](docs/DEVELOPING.md), [security](SECURITY.md)

## Licence and thanks

Chess Review is free software under the [GNU GPL, version 3 or later](LICENSE). It comes without any warranty.

It stands on the work of [Stockfish](https://stockfishchess.org), [python-chess](https://github.com/niklasf/python-chess), the [Lichess open database](https://database.lichess.org) and others: see [THIRD_PARTY.md](THIRD_PARTY.md). The project is independent and not connected to Chess.com or Lichess.
