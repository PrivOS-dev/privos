#!/bin/bash
# Downloads the files listed in stage3/G-sources.txt (lines "local-name URL bytes") into rootfs/sources:
#   * the web browser: Zen Browser's own prebuilt Linux build (the tarball of its GitHub release),
#   * the GTK 3 stack that its binary is linked against (GTK 3, ATK from at-spi2-core, gdk-pixbuf, libepoxy, shared-mime-info and
#     the X11 client libraries that are not in the image yet),
#   * the PulseAudio client library (the browser plays sound only through it; its build wants libsndfile) and
#   * the emoji and CJK fonts.
# Optional groups (stage3/G-sources-optional.txt, 4th column = group: fonts, icons) are NOT part of the approved list; they are fetched
# only when named in WITH_OPTIONAL, for example   WITH_OPTIONAL="icons" stage3/fetch-G.sh
# Files that are already there are skipped. The size of every download must be EXACTLY the size in the list (that is what was approved:
# a file that changed upstream stops the run). These files are untrusted data: nothing here is executed or unpacked on the host.
#
# What is verified:
#  * Zen: NOTHING that proves who built it. Zen publishes no signature and no build attestation for its releases. The only reference is
#    the SHA-256 that GitHub's release API shows for the asset (its "digest" field, read on 2026-12-25 and pinned below as ZEN_SHA256):
#    the tarball is checked against it. That shows the file is the one GitHub holds for the release, not who built it or from which source.
#  * GNOME tarballs and PulseAudio: the SHA-256 in the .sha256sum file next to them (same server as the tarball: transfer integrity only).
#  * every file: pinned at the first download in stage3/G-sources.sha256 (trust on first use) and checked on every later run.
# What is NOT verified: the PGP signatures of libsndfile (the .asc is stored, but its signer's public key was not part of the approved
# downloads), and of the GNOME, X.org, Debian and GitHub files; the fonts are only pinned. PulseAudio publishes no signature at all.
set -uo pipefail
cd "$(dirname "$0")/.."; source config.env
src="$LFS/sources"; mkdir -p "$src"
list=stage3/G-sources.txt; opt=stage3/G-sources-optional.txt; pins=stage3/G-sources.sha256
fail=0

ZEN_TARBALL=zen-1.28b.tar.xz
ZEN_SHA256=40c8bf8ca5027dec36fdaaacf455b773d1957685e8b5c620f2f5c3e15c596da4   # GitHub API, release 1.28b, asset zen.linux-x86_64.tar.xz

fetch_list() {      # fetch_list FILE [GROUPS]   (GROUPS: space-separated; for the optional list only those groups are fetched)
  local n u b g
  while read -r n u b g; do
    [ -z "$n" ] && continue
    if [ -n "${2+x}" ]; then case " $2 " in *" $g "*) ;; *) continue;; esac; fi
    if [ -s "$src/$n" ]; then echo "ok    $n"; continue; fi
    if curl -sSL --fail --proto '=https' --proto-redir '=https' --tlsv1.2 --retry 3 --connect-timeout 20 --max-time 3600 \
            --max-filesize $((b + 1024)) -o "$src/$n.part" "$u"; then
      if [ "$(stat -c %s "$src/$n.part")" = "$b" ]; then mv "$src/$n.part" "$src/$n"; echo "new   $n  $b bytes"
      else echo "WRONG SIZE $n: $(stat -c %s "$src/$n.part") bytes, approved $b" >&2; rm -f "$src/$n.part"; fail=1; fi
    else rm -f "$src/$n.part"; echo "MISSING $n $u" >&2; fail=1; fi
  done < "$1"
}
fetch_list "$list"
[ -n "${WITH_OPTIONAL:-}" ] && fetch_list "$opt" "$WITH_OPTIONAL"
[ "$fail" = 0 ] || { echo "download errors, stopping" >&2; exit 2; }
cd "$src"

# ---- the publishers' .sha256sum files (GNOME: name.sha256sum for name.tar.xz; PulseAudio: name.tar.xz.sha256sum)
check_sum() {       # check_sum TARBALL SUMFILE
  [ -s "$2" ] || return 0
  local want have
  want=$(awk -v f="$1" '{n=$2; sub(/^\*/, "", n)} n == f {print $1}' "$2"); have=$(sha256sum "$1" | awk '{print $1}')
  if [ -n "$want" ] && [ "$want" = "$have" ]; then echo "$1: SHA-256 matches the publisher's $2"
  else echo "$1: WRONG CHECKSUM (have $have, publisher says '$want')" >&2; fail=1; fi
}
for t in gtk-3.24.52 at-spi2-core-2.62.2 gdk-pixbuf-2.44.8 adwaita-icon-theme-51.0; do check_sum "$t.tar.xz" "$t.sha256sum"; done
check_sum pulseaudio-17.0.tar.xz pulseaudio-17.0.tar.xz.sha256sum
# (the sum file names the tarball "pulseaudio-17.0.tar.xz": the local name is the same)

# ---- Zen: the SHA-256 that GitHub shows for the release asset
if [ -s "$ZEN_TARBALL" ]; then
  have=$(sha256sum "$ZEN_TARBALL" | awk '{print $1}')
  if [ "$have" = "$ZEN_SHA256" ]; then echo "$ZEN_TARBALL: SHA-256 matches the digest of GitHub's release API (no signature exists: who built it is NOT verified)"
  else echo "$ZEN_TARBALL: WRONG SHA-256 (have $have, GitHub's digest $ZEN_SHA256)" >&2; fail=1; fi
fi
[ -s libsndfile-1.2.2.tar.xz.asc ] && echo "libsndfile-1.2.2.tar.xz: the .asc is stored but its PGP signature is NOT verified (no public key was approved for download)"
[ "$fail" = 0 ] || { echo "verification errors, not pinning" >&2; exit 3; }

# ---- pin everything that is here (trust on first use), check on every later run
cd - >/dev/null
names=$(awk 'NF >= 3 {print $1}' "$list" "$opt")
touch "$pins"
for n in $names; do
  [ -s "$src/$n" ] || continue
  if grep -q "  $n\$" "$pins"; then :; else (cd "$src" && sha256sum "$n") >> "$pins"; echo "pinned $n (trust on first use)"; fi
done
(cd "$src" && sha256sum -c --ignore-missing --quiet "$OLDPWD/$pins") && echo "all checksums ok" || { echo "CHECKSUM MISMATCH" >&2; exit 4; }
echo "DONE $(date +%T)"
