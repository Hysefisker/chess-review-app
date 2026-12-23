#!/bin/sh
# Removes Chess Review from a Mac or Linux computer. Your games stay, unless you say otherwise.
set -u
app="$(cd "$(dirname "$0")" && pwd)"
data="${CHESS_REVIEW_HOME:-$HOME/.chess-review}"
if [ ! -f "$app/installed.json" ]; then
  echo "This is not an installed copy of Chess Review." >&2
  exit 1
fi
"$app/python/bin/python3" -I "$app/launch.py" --quit
rm -rf "$HOME/Applications/Chess Review.app"
rm -f "${XDG_DATA_HOME:-$HOME/.local/share}/applications/chess-review.desktop"
rm -rf "$app" "$data/engine"
echo "Chess Review is removed."
answer=n
if [ "${1:-}" = "--delete-games" ]; then
  answer=y
elif [ -t 0 ]; then
  printf 'Delete your games and progress too (%s)? This cannot be undone. [y/N] ' "$data"
  read -r answer
fi
case "$answer" in
  y | Y | yes) rm -rf "$data"; echo "Your games are deleted." ;;
  *) echo "Your games are kept in $data." ;;
esac
