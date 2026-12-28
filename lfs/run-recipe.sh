#!/bin/bash
# usage: run-recipe.sh <recipe.sh> <sourcedir>   (resumable: .state/<rezept>.done)
set -euo pipefail
trap 'echo "FEHLER: $(basename "$recipe") (Zeile $LINENO)" >&2' ERR
recipe=$1; src=$2
st="${LFS:-}/.state"; mkdir -p "$st"; mk="$st/$(basename "$recipe").done"
[ -e "$mk" ] && { echo "skip $(basename "$recipe")"; exit 0; }
pkg=$(sed -n 's/^# PKG: //p' "$recipe")
if [ -n "$pkg" ]; then
  tb=$(ls "$src" | grep -iE "^${pkg//+/\\+}\.tar\.[a-z0-9]+$" | head -1 || true)
  [ -n "$tb" ] || { echo "kein Tarball fuer '$pkg'" >&2; exit 2; }
  cd "$src"; dir=$(tar -tf "$tb" | head -1 | cut -d/ -f1 || true)
  rm -rf "$dir"; tar --no-same-owner -xf "$tb"; cd "$dir"
fi
echo "=== $(basename "$recipe") ($(date +%T)) ==="
bash -eo pipefail "$recipe"
if [ -n "$pkg" ]; then cd "$src"; rm -rf "$dir"; fi
touch "$mk"
exit 0
