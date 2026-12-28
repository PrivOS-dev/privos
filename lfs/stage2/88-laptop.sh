#!/bin/bash
# Laptop basics (runs in the chroot, idempotent):
#   privos-battery     "PERCENT STATE" of the battery, for the bar and Settings > Power
#   privos-brightness  brightness of the screen and of the keyboard light (a normal user goes through systemd-logind, no polkit needed)
#   privos-lock-all    locks the screens of the desktop sessions
#   privos-sleep-lock.service  runs privos-lock-all before the computer sleeps (suspend from the power menu, the lid, the idle timer),
#                      so nobody who opens the lid sees the desktop without a password
# The keys (brightness, keyboard light, sleep) are bound in the Hyprland configuration (branding/session/hyprland.lua).
set -euo pipefail
B=/recipes/branding
for t in privos-battery privos-brightness privos-lock-all; do install -Dm755 $B/bin/$t /usr/bin/$t; done
for t in privos-brightness privos-lock-all; do
  python3 -I -c "import ast, sys; ast.parse(open(sys.argv[1]).read())" /usr/bin/$t
done
sh -n /usr/bin/privos-battery
install -d /etc/systemd/system/sleep.target.wants
cat > /etc/systemd/system/privos-sleep-lock.service <<'EOT'
[Unit]
Description=Lock the screens before the computer sleeps
Before=sleep.target
StopWhenUnneeded=yes

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/bin/privos-lock-all
TimeoutStartSec=10

[Install]
WantedBy=sleep.target
EOT
ln -sf ../privos-sleep-lock.service /etc/systemd/system/sleep.target.wants/privos-sleep-lock.service
# the lid: suspend (also on external power; with a screen or dock connected logind never suspends); Settings > Power changes it
install -d /etc/systemd/logind.conf.d
echo "laptop: ok"
