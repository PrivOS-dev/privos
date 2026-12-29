#!/bin/bash
# Normal user + graphical session (runs in the chroot; stage2.sh config calls this only once Hyprland is built).
# The password of "user" stays empty -> /etc/profile forces a personal one at the first login (never one set by the builder).
set -euo pipefail
B=/recipes/branding

for g in render seat; do getent group $g >/dev/null || groupadd -r $g; done
# (input: game controllers only, see below)
getent passwd user >/dev/null || useradd -m -u 1000 -U -G video,audio,input,render,seat -s /bin/bash -c "PrivOS user" user
passwd -d user >/dev/null

# Templates for new users (/etc/skel) and for the existing account
install -Dm644 $B/session/hyprland.lua  /etc/skel/.config/hypr/hyprland.lua
install -Dm644 $B/session/foot.ini      /etc/skel/.config/foot/foot.ini
install -Dm644 $B/session/user-dirs.dirs /etc/skel/.config/user-dirs.dirs
install -Dm644 $B/session/bashrc        /etc/skel/.bashrc
install -Dm644 $B/session/bash_profile  /etc/skel/.bash_profile
install -Dm755 $B/session/privos-desktop /usr/bin/privos-desktop
install -Dm755 $B/session/session-bus /usr/lib/privos/session-bus
install -Dm755 $B/bin/privos-wallpaper /usr/bin/privos-wallpaper
# The PrivOS shell (Quickshell): bar, notifications, launcher, lock screen
if [ -x /usr/bin/quickshell ]; then
  rm -rf /usr/share/privos/shell; install -d /usr/share/privos
  cp -a $B/shell /usr/share/privos/shell
  chmod -R go-w /usr/share/privos/shell
  install -Dm755 $B/bin/privos-shell /usr/bin/privos-shell
  # its helpers: screenshots, the PIN of the app lock and its part inside Hyprland, the night light (a small Wayland program)
  install -m755 $B/bin/privos-screenshot $B/bin/privos-pin /usr/bin/
  install -m644 $B/apps/applock.lua /usr/share/privos/applock.lua
  P=$(mktemp -d); X=$B/src/wlr-gamma-control-unstable-v1.xml; N=$P/wlr-gamma-control-unstable-v1
  wayland-scanner client-header $X $N-client-protocol.h
  wayland-scanner private-code $X $N.c
  gcc -std=gnu11 -O2 -Wall -Wextra -D_FORTIFY_SOURCE=3 -fstack-protector-strong -fcf-protection -fPIE -pie -Wl,-z,relro,-z,now -s -I$P \
    -o /usr/bin/privos-nightlight $B/src/privos-nightlight.c $N.c -lwayland-client -lm
  rm -r "$P"
  install -Dm644 $B/session/privos-settings.desktop /usr/share/applications/privos-settings.desktop
  install -Dm644 $B/session/privos-settings.svg /usr/share/icons/hicolor/scalable/apps/privos-settings.svg
  install -Dm644 $B/session/application-x-executable.svg /usr/share/icons/hicolor/scalable/mimetypes/application-x-executable.svg      # a program without a picture
fi
# The launcher lists /usr/share/applications: hide what makes no sense there
rm -f /usr/share/applications/gvim.desktop          # there is no GUI vim in this image
# foot stays installed as the fallback terminal (Super+Shift+Enter), kitty is the one in the launcher
for f in foot footclient foot-server; do
  d=/usr/share/applications/$f.desktop
  if [ -e "$d" ] && ! grep -q '^NoDisplay=' "$d"; then sed -i '0,/^\[Desktop Entry\]/s//[Desktop Entry]\nNoDisplay=true/' "$d"; fi
done
cp -a /etc/skel/. /home/user/
chown -R user:user /home/user
chmod 700 /home/user

# Cursor theme (plume-pixel) as the default
rm -rf /usr/share/icons/plume-pixel; cp -a $B/cursors/plume-pixel /usr/share/icons/
install -d /usr/share/icons/default
printf '[Icon Theme]\nInherits=plume-pixel\n' > /usr/share/icons/default/index.theme

# Runtime directory for uid 1000 (there is no PAM/pam_systemd) and the seat daemon
printf 'd /run/user/1000 0700 1000 1000 -\n' > /etc/tmpfiles.d/privos-runtime.conf
systemctl enable seatd.service

# Who can read what is typed. A program gets its keys from the window manager, and only while its window is in front. The device files of the keyboard and the mouse
# would give it every key of every program, also the password of the lock screen, and an app from Flathub that asks for "all devices" (many do, for a webcam or a controller)
# finds them there. So they are root's: seatd opens them for the desktop. The group "input" is for game controllers only: games read these directly.
install -d -m755 /etc/udev/rules.d
cat > /etc/udev/rules.d/72-privos-input.rules <<'EOT'
SUBSYSTEM!="input", GOTO="privos_input_end"
ACTION=="remove", GOTO="privos_input_end"
ENV{ID_INPUT_JOYSTICK}=="?*", ENV{ID_INPUT_KEYBOARD}!="?*", ENV{ID_INPUT_MOUSE}!="?*", ENV{ID_INPUT_TOUCHPAD}!="?*", ENV{ID_INPUT_TABLET}!="?*", GOTO="privos_input_end"
GROUP="root", MODE="0600", TAG-="uaccess"
LABEL="privos_input_end"
EOT
udevadm verify --no-style /etc/udev/rules.d/72-privos-input.rules
echo "session: ok (user, Hyprland-Config, foot as fallback, Cursor, seatd)"
