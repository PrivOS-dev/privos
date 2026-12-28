#!/bin/bash
# PrivOS-Branding ins System: Icons, Logo, Wallpaper, Login-Banner (laeuft im chroot, siehe stage2.sh config).
# Die Dateien erzeugt assets/make-assets.py aus dem Original-Logo nach lfs/branding/.
set -euo pipefail
B=/recipes/branding
for n in 16 22 24 32 48 64 96 128 256 512; do
  install -Dm644 $B/privos-mark-$n.png /usr/share/icons/hicolor/${n}x${n}/apps/privos.png
  ln -sf privos.png /usr/share/icons/hicolor/${n}x${n}/apps/distributor-logo.png
done
install -Dm644 $B/privos-mark-256.png /usr/share/pixmaps/privos.png
install -Dm644 $B/privos-logo.png /usr/share/privos/logo.png
install -Dm644 $B/logo.ansi /usr/share/privos/logo.ansi
install -dm755 /usr/share/backgrounds/privos
install -m644 $B/wallpaper-*.png /usr/share/backgrounds/privos/
ln -sf wallpaper-2560x1440.png /usr/share/backgrounds/privos/default.png

# Login-Banner: agetty gibt /etc/issue vor "login:" aus und wertet Backslashes aus -> keine im Banner erlaubt
if grep -q '\\' $B/logo.ansi; then echo "Banner enthaelt einen Backslash" >&2; exit 1; fi
install -m644 $B/logo.ansi /etc/issue
echo "branding: ok ($(ls /usr/share/icons/hicolor/*/apps/privos.png | wc -l) Icons, Wallpaper, Banner)"
