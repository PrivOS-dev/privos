#!/bin/bash
# Downloads the files listed in stage3/F-sources.txt (lines "name URL") into rootfs/sources: the audio stack (ALSA, WirePlumber),
# Wi-Fi (iwd, ell, the wireless regulatory database), disk encryption (cryptsetup, popt, json-c, LVM2's device mapper), Intel microcode,
# the linux-firmware tarball and Sound Open Firmware (sof-bin: the firmware of the sound chips of recent Intel and some AMD laptops).
# Files that are already there are skipped. These files are untrusted data: nothing here is executed or unpacked on the host.
# The SHA-256 of four files was read from the publisher's own page (below) and must match; for the others the sums are pinned
# at the first download in stage3/F-sources.sha256 (trust on first use) and checked on every later run.
# The GPG signatures of the kernel.org / alsa-project.org files are NOT checked (that needs more key downloads).
set -uo pipefail
cd "$(dirname "$0")/.."; source config.env
src="$LFS/sources"; mkdir -p "$src"
while read -r n u; do
  [ -z "$n" ] && continue
  if [ -s "$src/$n" ]; then echo "ok    $n"; continue; fi
  if curl -sSL --fail --proto '=https' --tlsv1.2 --retry 3 --connect-timeout 20 --max-time 3600 -o "$src/$n.part" "$u"; then
    mv "$src/$n.part" "$src/$n"; echo "neu   $n  $(stat -c %s "$src/$n") bytes"
  else rm -f "$src/$n.part"; echo "FEHLT $n $u" >&2; fi
done < stage3/F-sources.txt
cd "$src"
pin() { have=$(sha256sum "$1" | awk '{print $1}'); [ "$have" = "$2" ] && echo "$1: SHA-256 matches the publisher's page" || { echo "$1: WRONG CHECKSUM ($have)" >&2; exit 3; }; }
# wireplumber: SHA256 in the PGP-signed wireplumber_0.5.21-1.dsc of Debian; popt: GitHub release page; json-c: GitHub release page
pin wireplumber_0.5.21.orig.tar.gz 0dda5d2731eda080dcddde0367d17ef0d71194ad348e9ab2e6e4d8c3a29d7d31
pin popt-1.19.tar.gz c25a4838fc8e4c1c8aacb8bd620edb3084a3d63bf8987fdad3ca2758c63240f9
pin json-c-0.19.tar.gz 37ad0249902e301bd9052bf712e511fcc6acff4ecaad4b5900aad9ce564e26de
# sof-bin: the digest that GitHub's API gives for the release asset (api.github.com/repos/thesofproject/sof-bin/releases/latest, 2026-10)
pin sof-bin-2026.09.2.tar.gz 5f7bc30b2b5c1e6b0da55a33fc44e2b7f56ae9b06952edcde614f51ef6b943e1
names=$(awk '{print $1}' "$OLDPWD/stage3/F-sources.txt")
if [ -e "$OLDPWD/stage3/F-sources.sha256" ]; then sha256sum -c "$OLDPWD/stage3/F-sources.sha256" --quiet && echo "all checksums ok"
else sha256sum $names > "$OLDPWD/stage3/F-sources.sha256"; echo "checksums pinned now (trust on first use)"; fi
echo "DONE $(date +%T)"
