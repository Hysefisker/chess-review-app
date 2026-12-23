#!/bin/sh
# Installs Chess Review on a Mac or on Linux, or updates it. Nothing needs to be installed first, and it needs no password:
#
#   curl -fsSL https://github.com/@REPO@/releases/latest/download/install.sh | sh
#
# It puts the app and its own copy of Python in ~/.local/share/chess-review and downloads Stockfish. Your games are in
# ~/.chess-review and stay when you update. To remove the app: sh ~/.local/share/chess-review/uninstall.sh
set -eu

main() {
  repo="@REPO@"
  base="${CHESS_REVIEW_DOWNLOADS:-https://github.com/$repo/releases/latest/download}"
  share="${XDG_DATA_HOME:-$HOME/.local/share}"
  app="$share/chess-review"
  py_version=3.13.18
  py_base="${CHESS_REVIEW_PYTHON_URL:-https://github.com/astral-sh/python-build-standalone/releases/download/20261215}"

  [ "$(id -u)" != 0 ] || [ -n "${CHESS_REVIEW_ROOT_OK:-}" ] ||
    fail "Please run this without sudo: Chess Review installs into your own folder."
  for tool in tar uname mktemp; do have "$tool" || fail "This computer has no '$tool', which the installer needs."; done
  have curl || have wget || fail "Please install curl first."

  system="$(uname -s)" cpu="$(uname -m)"
  # a Terminal that runs under Rosetta says x86_64 on a Mac with an Apple chip
  if [ "$system" = Darwin ] && [ "$(sysctl -n hw.optional.arm64 2>/dev/null || echo 0)" = 1 ]; then cpu=arm64; fi
  case "$cpu" in amd64) cpu=x86_64 ;; arm64) cpu=aarch64 ;; esac
  case "$system-$cpu" in
    Darwin-aarch64)
      target=aarch64-apple-darwin
      py_sha=d48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8 ;;
    Darwin-x86_64)
      target=x86_64-apple-darwin
      py_sha=f42a1c210e73a27dcbecb5bafc0ef6733b5d9f2606c73fc714ecef3e3428cfc0 ;;
    Linux-aarch64)
      target=aarch64-unknown-linux-gnu
      py_sha=6ba18019c976442543df14609e3c8d32943a85dff417900cea3fc9290a61748d ;;
    Linux-x86_64)
      target=x86_64-unknown-linux-gnu
      py_sha=ff74eb4cbfedf13968cb04545b4626bbcd1c05bf976f7dbaa625cb5143ef44b7 ;;
    *) fail "Sorry, there is no ready-made version for this computer ($system $cpu)." ;;
  esac
  for f in /lib/ld-musl-*; do
    [ ! -e "$f" ] || [ -e /lib64/ld-linux-x86-64.so.2 ] || [ -e /lib/ld-linux-aarch64.so.1 ] ||
      fail "Sorry, this Linux (musl, such as Alpine) is not supported: Stockfish has no ready-made version for it."
  done

  mkdir -p "$app"
  tmp="$(mktemp -d "$app/install.XXXXXX")"
  trap 'rm -rf "$tmp"' EXIT
  trap 'exit 1' INT TERM

  echo "Downloading Chess Review..."
  get "$base/SHA256SUMS" "$tmp/SHA256SUMS"
  get "$base/ChessReview-app.zip" "$tmp/app.zip"
  want="$(sed -n 's/^\([0-9a-f]*\)  ChessReview-app\.zip$/\1/p' "$tmp/SHA256SUMS")"
  check "$tmp/app.zip" "$want"

  if [ "$(cat "$app/python/.pinned" 2>/dev/null || :)" != "$py_sha" ]; then
    echo "Downloading Python (about 25 MB)..."
    get "$py_base/cpython-$py_version+20261215-$target-install_only_stripped.tar.gz" "$tmp/python.tar.gz"
    check "$tmp/python.tar.gz" "$py_sha"
    tar xzf "$tmp/python.tar.gz" -C "$tmp"
    echo "$py_sha" >"$tmp/python/.pinned"
    new_python="$tmp/python"
  else
    new_python="$app/python"
  fi
  "$new_python/bin/python3" -I -c 'import ssl, sqlite3' ||
    fail "The downloaded Python does not run on this computer. Your system may be too old."
  "$new_python/bin/python3" -I -m zipfile -e "$tmp/app.zip" "$tmp/app"
  version="$(cat "$tmp/app/VERSION")"
  case "$version" in '' | *[!0-9.]*) fail "The download does not contain what was expected." ;; esac

  # everything is here and checked: now stop the old one (if any) and put the new one in its place
  if [ -f "$app/launch.py" ] && [ -x "$app/python/bin/python3" ]; then
    "$app/python/bin/python3" -I "$app/launch.py" --quit || :
  fi
  if [ "$new_python" != "$app/python" ]; then
    rm -rf "$app/python"
    mv "$tmp/python" "$app/python"
  fi
  rm -rf "$app/app-$version"
  mv "$tmp/app" "$app/app-$version"
  cp "$app/app-$version/launch.py" "$app/app-$version/uninstall.sh" "$app/"
  echo '{"kind": "unix"}' >"$app/installed.json"
  echo "app-$version" >"$app/current.txt"
  rm -f "$app/next.txt"
  for old in "$app"/app-*; do
    [ "$old" = "$app/app-$version" ] || rm -rf "$old"
  done

  "$app/python/bin/python3" -I "$app/launch.py" --engine ||
    echo "Chess Review works without it for now, and offers to download it again."

  if [ "$system" = Darwin ]; then mac_app; else linux_menu; fi
  echo
  echo "Chess Review $version is installed. $where"
  echo "It opens in your browser now."
  [ -n "${CHESS_REVIEW_NO_START:-}" ] || "$app/python/bin/python3" -I "$app/launch.py"
}

mac_app() {
  # made on this computer, so macOS does not ask questions about a downloaded program
  bundle="$HOME/Applications/Chess Review.app"
  rm -rf "$bundle"
  mkdir -p "$bundle/Contents/MacOS" "$bundle/Contents/Resources"
  cp "$app/app-$version/icon.icns" "$bundle/Contents/Resources/icon.icns"
  cat >"$bundle/Contents/MacOS/chess-review" <<EOF
#!/bin/sh
exec "$app/python/bin/python3" -I "$app/launch.py"
EOF
  chmod +x "$bundle/Contents/MacOS/chess-review"
  cat >"$bundle/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>Chess Review</string>
<key>CFBundleIdentifier</key><string>io.github.chess-review</string>
<key>CFBundleVersion</key><string>$version</string>
<key>CFBundleShortVersionString</key><string>$version</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleExecutable</key><string>chess-review</string>
<key>CFBundleIconFile</key><string>icon</string>
<key>LSUIElement</key><true/>
<key>LSArchitecturePriority</key><array><string>arm64</string><string>x86_64</string></array>
</dict></plist>
EOF
  where="Next time, open Chess Review from Launchpad, Spotlight or the Applications folder in your home folder."
}

linux_menu() {
  mkdir -p "$share/applications"
  cat >"$share/applications/chess-review.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Chess Review
Comment=See what went wrong in your chess games
Exec="$app/python/bin/python3" -I "$app/launch.py"
Icon=$app/app-icon.png
Terminal=false
Categories=Game;BoardGame;
Actions=quit;

[Desktop Action quit]
Name=Stop Chess Review
Exec="$app/python/bin/python3" -I "$app/launch.py" --quit
EOF
  cp "$app/app-$version/chessreview/static/icon.png" "$app/app-icon.png"
  where="Next time, open Chess Review from your applications menu."
}

have() { command -v "$1" >/dev/null 2>&1; }

fail() {
  echo "$1" >&2
  exit 1
}

get() {
  if have curl; then
    curl -fsSL --retry 3 -o "$2" "$1" || fail "Downloading failed. Check your internet connection and try again."
  else
    wget -q -O "$2" "$1" || fail "Downloading failed. Check your internet connection and try again."
  fi
}

check() {
  if have sha256sum; then sum="$(sha256sum "$1")"; else sum="$(shasum -a 256 "$1")"; fi
  [ "${sum%% *}" = "${2:-missing}" ] || fail "A downloaded file is not the expected one. Nothing was installed. Please try again later."
}

main "$@"   # at the very end: a download that stops halfway does nothing
