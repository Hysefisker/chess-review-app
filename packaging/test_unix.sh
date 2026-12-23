#!/bin/sh
# Tests install.sh the way a stranger uses it (ci.yml): packaging/test_unix.sh DIST
# DIST is what packaging/build.py made. Uses a home folder of its own.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
work="$(mktemp -d)"
cp -R "$1" "$work/dist"
mkdir "$work/my home"
export HOME="$work/my home" CHESS_REVIEW_NO_BROWSER=1 CHESS_REVIEW_DOWNLOADS=http://127.0.0.1:8765
unset XDG_DATA_HOME
data="$HOME/.chess-review" app="$HOME/.local/share/chess-review"
(cd "$work/dist" && exec python3 -m http.server 8765 --bind 127.0.0.1 >/dev/null 2>&1) &
server=$!
trap 'kill $server; cat "$data/app.log" 2>/dev/null | tail -40 || :' EXIT
sleep 2

echo "--- install"
curl -fsSL "$CHESS_REVIEW_DOWNLOADS/install.sh" | sh
"$app/python/bin/python3" -I "$app/launch.py" --cli import-pgn "$here/../tests/data/mini.pgn" --username alice
python3 "$here/smoke.py" "$data" --engine
echo "--- again, while it runs"
curl -fsSL "$CHESS_REVIEW_DOWNLOADS/install.sh" | sh
echo "--- an update from the page"
python3 "$here/fake_update.py" "$work/dist" 99.0.0
python3 "$here/smoke.py" "$data" --update 99.0.0
echo "--- uninstall"
sh "$app/uninstall.sh" </dev/null
[ ! -e "$app" ]
[ -f "$data/review.db" ]
[ -z "$(ls "$HOME/Applications" 2>/dev/null || :)" ]
trap 'kill $server; rm -rf "$work"' EXIT
echo "ALL OK"
