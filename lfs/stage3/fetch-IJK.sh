#!/bin/bash
# Downloads the sources of the groups I (the pixel font), J (what the graphics drivers need to be built), K (xdg-desktop-portal, quirc, GotaTun) and
# L (sharing the screen, the chip of the computer) into rootfs/sources. Files that are there already are skipped, and every file is compared with the pinned SHA-256 (*-sources.sha256).
# The crates of J and K (small pieces of Rust source) are named by that list itself: crates-X/NAME-VERSION comes from static.crates.io.
# Nothing is executed. One file is a finished program: cbindgen, which runs only inside the build.
set -uo pipefail
cd "$(dirname "$0")/.."; source config.env
here=$PWD/stage3 src=$LFS/sources; mkdir -p "$src/crates-bindgen" "$src/crates-mesa" "$src/crates-gotatun"
bad=0
get() {   # NAME ADDRESS
  if [ -s "$src/$1" ]; then return 0; fi
  if curl -sSL --fail --proto '=https' --tlsv1.2 --retry 3 --connect-timeout 20 --max-time 3600 -o "$src/$1.part" "$2"; then
    mv "$src/$1.part" "$src/$1"; echo "new      $1"
  else rm -f "$src/$1.part"; echo "MISSING  $1  $2" >&2; bad=1; fi
}
while read -r name url; do get "$name" "$url"; done < <(cat "$here/J-sources.txt" "$here/K-sources.txt" "$here/L-sources.txt")
while read -r _ name; do
  case $name in crates-*) ;; *) continue ;; esac
  n=${name#*/}; n=${n%.crate}; n=${n%.tar.gz}
  get "$name" "https://static.crates.io/crates/${n%-*}/$n.crate"
done < <(cat "$here/J-sources.sha256" "$here/K-sources.sha256")
if [ ! -s "$src/TerminessNerdFontMono-3.5.1-Bold.ttf" ]; then
  t=$(mktemp -d) && get Terminus-nerd-3.5.1.tar.xz "$(awk '$1 == "Terminus.tar.xz" {print $2}' "$here/I-sources.txt")" &&
    tar -xJf "$src/Terminus-nerd-3.5.1.tar.xz" -C "$t" TerminessNerdFontMono-Regular.ttf TerminessNerdFontMono-Bold.ttf LICENSE.txt &&
    mv "$t/TerminessNerdFontMono-Regular.ttf" "$src/TerminessNerdFontMono-3.5.1-Regular.ttf" && mv "$t/TerminessNerdFontMono-Bold.ttf" "$src/TerminessNerdFontMono-3.5.1-Bold.ttf" &&
    mv "$t/LICENSE.txt" "$src/Terminess-3.5.1-LICENSE.txt" && rmdir "$t" || bad=1
fi
cd "$src" && sha256sum -c --quiet "$here/I-sources.sha256" "$here/J-sources.sha256" "$here/K-sources.sha256" "$here/L-sources.sha256" && [ $bad = 0 ] &&
  echo "groups I to L: all there, all checksums ok"
