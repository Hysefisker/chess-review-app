# Security

**Found a security problem?** Please don't open a public issue. [Report it privately](https://github.com/Hysefisker/chess-review-app/security/advisories/new) on GitHub: what can happen, and how to see it. You need a free GitHub account.

This is a small project by volunteers. You should get an answer within about two weeks. Only the newest version gets fixes.

**How the app is meant to protect you**
- It only listens on your own computer (127.0.0.1). Other devices can't open it.
- It refuses requests that other websites try to make to it.
- It needs no password and no account, and never asks for one.
- It gets public games from Chess.com and Lichess, new versions from this GitHub project, and Stockfish from Stockfish's own GitHub project. It sends no games anywhere.

If something gets around one of these, that is a security problem, and we want to know.
