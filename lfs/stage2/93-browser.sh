#!/bin/bash
# privos browser (runs in the chroot, idempotent): Zen Browser (installed unchanged in /usr/lib/zen by stage3/G-050-zen.sh) gets its
# PrivOS settings, the start script, the launcher entry and the GTK 3 settings.
# What the settings do and do not protect against is written down in docs/SECURITY.md ("The web browser").
set -euo pipefail
B=/recipes/branding/browser
ZEN=/usr/lib/zen

[ -x $ZEN/zen-bin ] && [ -e /usr/lib/libgtk-3.so.0 ] || { echo "browser: Zen or GTK 3 is missing (run ./stage3.sh G)" >&2; exit 1; }

# The browser that Zen replaced (Firefox ESR, until 2026-12-25) must not stay behind in a tree that was built with it
rm -rf /usr/lib/firefox /root/.mozilla /root/.config/mozilla /root/.cache/mozilla
rm -f /usr/bin/firefox /usr/share/applications/firefox.desktop /usr/share/icons/hicolor/*/apps/firefox.png /etc/privos/box/browser.d/20-firefox.conf

# The settings sit next to the program, root-owned: the desktop user cannot change policies.json or privos.cfg.
# (A policies.json that does not parse switches ALL policies off without a word, so it is parsed here.)
python3 -I -c "import json, sys; json.load(open(sys.argv[1]))" $B/policies.json
install -Dm644 $B/policies.json  $ZEN/distribution/policies.json
install -Dm644 $B/autoconfig.js  $ZEN/defaults/pref/autoconfig.js
install -Dm644 $B/privos.cfg     $ZEN/privos.cfg
# the first line of an AutoConfig file is ignored by the browser: it must be a comment, or the first setting is lost
head -n 1 $ZEN/privos.cfg | grep -q '^//'

# the start script on the PATH (Wayland only, no crash dumps, no accessibility bus), the launcher entry and the icons
install -Dm755 $B/zen          /usr/bin/zen
# the look of the desktop for the browser's own window and pages: two small files in the profile fetch these (put there by the start script)
rm -rf /usr/share/privos/zen /usr/share/privos/zen-frame.css
for f in colors window pages userChrome userContent; do install -Dm644 $B/look/$f.css /usr/share/privos/zen/$f.css; done
install -Dm644 $B/zen.desktop  /usr/share/applications/zen.desktop
install -Dm644 $B/zen-open.desktop /usr/share/applications/zen-open.desktop    # files and links that another program opens; not in the launcher
for s in 16 32 48 64 128; do
  install -Dm644 $ZEN/browser/chrome/icons/default/default$s.png /usr/share/icons/hicolor/${s}x${s}/apps/zen.png
done
# No system icon cache: one made here would not know the icons that later steps install (the Qt shell would miss them)
rm -f /usr/share/icons/hicolor/icon-theme.cache

# GTK 3 (only the browser uses it, for its file dialogs): the colours of the desktop, no title bar buttons, the PrivOS cursor
install -Dm644 $B/gtk3-settings.ini /etc/gtk-3.0/settings.ini
install -Dm644 $B/gtk3-theme.css /usr/share/themes/PrivOS/gtk-3.0/gtk.css
rm -rf /usr/share/icons/PrivOS; python3 -I $B/gtk3-icons.py /usr/share/icons/PrivOS
install -Dm644 $B/gtk3-dialogs.gschema.override /usr/share/glib-2.0/schemas/privos.gschema.override
glib-compile-schemas --strict /usr/share/glib-2.0/schemas

# at-spi2-core (GTK 3 needs its libraries) ships an autostart entry for the accessibility bus: nothing here would use it
rm -f /etc/xdg/autostart/at-spi-dbus-bus.desktop

# The build leaves no personal settings behind
rm -rf /root/.zen /root/.config/zen /root/.cache/zen /root/.config/mozilla /root/.cache/mozilla
echo "browser: ok ($(sed -n 's/^Version=//p' $ZEN/application.ini | head -n 1) Zen, Gecko $(sed -n 's/^Milestone=//p' $ZEN/platform.ini | head -n 1), /usr/bin/zen, $(du -sm $ZEN | cut -f1) MB in $ZEN)"
