# Helping out

Thank you! You don't have to be a programmer.

**Something is wrong or unclear?** [Open an issue](https://github.com/Hysefisker/chess-review-app/issues/new/choose). A wrong label on a move or a bad note in an opening course counts too: say which move, and what you expected.

**You want to change the code?**
1. For anything bigger than a small fix, open an issue first, so nobody does work for nothing.
2. [docs/DEVELOPING.md](docs/DEVELOPING.md) says how to set it up, where things are, and how to add an opening course.
3. Add a test for what you change and run `python -m pytest`.
4. Keep it small and readable, like the code around it. Texts in the app are short and in plain English, for chess players.

A few things stay as they are: the app works without an account, games stay on the player's computer, and every remark about a game comes from something the code really checked.

Never put real names, email addresses or other people's games in an issue, a test or a picture. Your contribution is published under the project's licence, [GPL-3.0-or-later](LICENSE).
