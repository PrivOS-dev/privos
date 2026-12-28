#!/bin/bash
# Flatpak (runs in the chroot, idempotent): apps from Flatpak repositories in a sandbox, installed per user.
# The programs themselves come from stage3 group H (libostree, bubblewrap, xdg-dbus-proxy, flatpak, ...); this script installs what
# is PrivOS's own:
#   /usr/share/privos/flatpak/flathub.flatpakrepo + flathub.fpr   the Flathub repository file (with its signing key) and the fingerprint
#                                                                 that key must have; nothing is added until the user runs setup
#   /usr/lib/privos/flatpak/privos_flatpak/                       the Python package (command line and the back end of the Apps window)
#   /usr/bin/privos-flatpak                                       setup / status / add-remote / key-info / backend
#   /usr/share/applications/privos-apps.desktop, the icon         the launcher entry of the Apps window (`privos-shell apps`)
#   /usr/share/flatpak/triggers/gtk-icon-cache.trigger            replaces Flatpak's own: no icon cache, so that an app installed while
#                                                                 the shell runs shows its icon in the launcher at once (docs/FLATPAK.md)
# No system installation, no system helper (it needs polkit): docs/FLATPAK.md says what that means. The portals come from 97-portal.sh.
set -euo pipefail
B=/recipes/branding/flatpak
for p in flatpak bwrap xdg-dbus-proxy; do
  command -v "$p" >/dev/null || { echo "flatpak: $p is missing: run ./stage3.sh H first" >&2; exit 1; }
done
# bubblewrap has had no setuid mode since 0.12 and must not get one: it works with user namespaces (CONFIG_USER_NS=y)
test ! -u /usr/bin/bwrap
# no setuid fusermount3 either (97-portal.sh installs one that has no rights and asks for the one place that is needed)
test ! -u /usr/bin/fusermount3

install -Dm644 $B/flathub.flatpakrepo /usr/share/privos/flatpak/flathub.flatpakrepo
install -Dm644 $B/flathub.fpr         /usr/share/privos/flatpak/flathub.fpr
rm -rf /usr/lib/privos/flatpak/privos_flatpak
install -d -m755 /usr/lib/privos/flatpak/privos_flatpak
install -m644 $B/privos_flatpak/*.py  /usr/lib/privos/flatpak/privos_flatpak/
install -Dm755 $B/privos-flatpak      /usr/bin/privos-flatpak
# the launcher entry and icon of the Apps window (its QML is part of the Plume shell: branding/shell/Apps*.qml)
install -Dm644 $B/privos-apps.desktop /usr/share/applications/privos-apps.desktop
install -Dm644 $B/privos-apps.svg     /usr/share/icons/hicolor/scalable/apps/privos-apps.svg
# The icon cache of the system theme (made by 93-browser.sh) does not list what later steps install (privos-apps here, privos-files in 97),
# and the shell's toolkit believes a cache that looks valid: the launcher showed the "icon missing" pattern for such an icon (measured: "Files"
# on image 5, which was built on an existing root; a build from scratch was not tried, there "Apps" may be missing too). Without a cache every program looks into
# the icon folders itself, so no later step has to remember to refresh it.
rm -f /usr/share/icons/hicolor/icon-theme.cache
# Flatpak's icon trigger makes an icon cache that goes stale; a program that has read it never sees later icons (measured with the shell)
install -Dm755 $B/gtk-icon-cache.trigger /usr/share/flatpak/triggers/gtk-icon-cache.trigger
grep -q "PrivOS" /usr/share/flatpak/triggers/gtk-icon-cache.trigger
test ! -e /usr/share/icons/hicolor/icon-theme.cache
! grep -v '^ *#' /usr/share/flatpak/triggers/gtk-icon-cache.trigger | grep -q "gtk-update-icon-cache" || { echo "flatpak: the icon trigger still makes a cache" >&2; exit 1; }
for f in /usr/lib/privos/flatpak/privos_flatpak/*.py /usr/bin/privos-flatpak; do
  python3 -I -c "import ast, sys; ast.parse(open(sys.argv[1]).read())" "$f"
done

# no remote is preconfigured for the system installation: /etc/flatpak/remotes.d stays empty (Flathub goes into each user's own
# installation, after the fingerprint check of `privos-flatpak setup`)
rm -f /etc/flatpak/remotes.d/*.flatpakrepo 2>/dev/null || true

# the shipped Flathub file and its fingerprint agree, and flatpak takes them into a throw-away installation (no network)
privos-flatpak selftest
