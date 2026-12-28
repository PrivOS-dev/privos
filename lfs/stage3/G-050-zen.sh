#!/bin/bash
# PKG: zen-1.28b
source /recipes/stage3/lib-B.sh
# Zen Browser's own build for Linux x86_64 (the tarball of its GitHub release 1.28b, Gecko 162.0.2). There is NO signature and no build
# attestation for it: stage3/fetch-G.sh only checks the SHA-256 that GitHub's API shows for the file. It is installed as it is: PrivOS does
# not patch or rebuild it. The settings (policies, autoconfig, launcher, wrapper) come from stage2/93-browser.sh.
# Cwd is the unpacked "zen" directory.
rm -rf /usr/lib/zen
install -d -m755 /usr/lib/zen
cp -a --no-preserve=ownership . /usr/lib/zen/
chown -R 0:0 /usr/lib/zen; chmod -R go-w,a+rX /usr/lib/zen
# Not needed (and not wanted) in an OS that is updated as a whole and sends nothing to the browser's makers:
#   updater    the in-place updater (updates are switched off by policy; the OS is replaced as a whole)
#   pingsender sends the telemetry "shutdown ping" (telemetry is off)
rm -f /usr/lib/zen/updater /usr/lib/zen/pingsender
# The browser that Zen replaced (Firefox ESR, until 2026-12-25): nothing of it stays in the image
rm -rf /usr/lib/firefox
rm -f /usr/bin/firefox /usr/share/applications/firefox.desktop /usr/share/icons/hicolor/*/apps/firefox.png \
      /etc/privos/box/browser.d/20-firefox.conf /recipes/stage3/G-050-firefox.sh /.state/G-050-firefox.sh.done
du -sh /usr/lib/zen
echo "--- libraries that Zen cannot find (must be empty):"
for f in /usr/lib/zen/zen-bin /usr/lib/zen/*.so /usr/lib/zen/gmp-clearkey/0.1/*.so /usr/lib/zen/gfxtest; do
  # (the browser's own libraries - NSS, NSPR, libmozgtk ... - sit next to the program and are loaded from there in the order of
  # dependentlibs.list, so ldd on a single library lists them as "not found": they are not the missing ones)
  ldd "$f" 2>&1 | sed -n 's/^[[:space:]]*\(.*\) => not found$/\1/p' | while read -r n; do
    [ -e "/usr/lib/zen/$n" ] || echo "MISSING for $f: $n"
  done
done
echo "--- end"
