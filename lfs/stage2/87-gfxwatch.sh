#!/bin/bash
# Graphics drivers, and what happens when one fails (docs/HARDWARE.md; runs in the chroot, idempotent):
#   privos-gfxwatch  runs at every start; when a graphics driver took the screen from the firmware and failed, so that the computer has no
#                    picture at all, it restarts once with the boot menu entry "safe graphics" (nomodeset)
#   privos-graphics  tries at every start whether the card draws right (gfx-try), and remembers how it went: the card draws the desktop, or the processor
#   privos-session   starts the desktop, and again when it crashes; with the processor when the card cannot do it
#   privos-gfxmode   shows / sets what is used (/boot/grub/grubenv: saved_entry, and privos-graphics)
# The boot menu entries and the environment block are made by 50-boot.sh (and by the installer for installed systems).
set -euo pipefail
B=/recipes/branding
install -Dm755 $B/bin/privos-gfxwatch /usr/bin/privos-gfxwatch
install -Dm755 $B/bin/privos-gfxmode  /usr/bin/privos-gfxmode
for t in privos-gfxwatch privos-gfxmode; do
  python3 -I -c "import ast, sys; ast.parse(open(sys.argv[1]).read())" /usr/bin/$t
done
command -v grub-editenv >/dev/null || { echo "gfxwatch: grub-editenv is missing" >&2; exit 1; }
install -d -m755 /var/lib/privos
install -d /etc/systemd/system/multi-user.target.wants
cat > /etc/systemd/system/privos-gfxwatch.service <<'EOT'
[Unit]
Description=Safe graphics when a graphics driver leaves no screen
After=systemd-udevd.service systemd-udev-trigger.service
ConditionPathExists=!/etc/privos/no-gfxwatch

[Service]
Type=simple
ExecStart=/usr/bin/privos-gfxwatch
Nice=10
NoNewPrivileges=yes
PrivateNetwork=yes
ProtectHome=yes
ProtectSystem=strict
ReadWritePaths=-/boot/grub -/var/lib/privos

[Install]
WantedBy=multi-user.target
EOT
ln -sf ../privos-gfxwatch.service /etc/systemd/system/multi-user.target.wants/privos-gfxwatch.service

# ---- who draws the desktop
L=/usr/lib/privos
C='gcc -std=gnu11 -O2 -Wall -Wextra -Werror -D_FORTIFY_SOURCE=3 -fstack-protector-strong -fcf-protection -fPIE -pie -Wl,-z,relro,-z,now -s'
$C -o $L/gfx-try $B/src/gfx-try.c -lEGL -lGLESv2 -lgbm
$C -o $L/privos-session $B/src/privos-session.c
install -m755 $B/graphics/graphics $L/graphics
python3 -I -c "import ast, sys; ast.parse(open(sys.argv[1]).read())" $L/graphics
# (the program that tries the card runs as nobody. It needs whatever a driver needs, so there is no filter for system calls here.)
box='CapabilityBoundingSet=CAP_SETUID CAP_SETGID CAP_KILL
NoNewPrivileges=yes
PrivateNetwork=yes
PrivateTmp=yes
ProtectHome=yes
ProtectSystem=strict
ReadWritePaths=-/run/privos -/var/lib/privos
ProtectControlGroups=yes
ProtectKernelModules=yes
ProtectKernelTunables=yes
ProtectClock=yes
ProtectHostname=yes
RestrictAddressFamilies=AF_UNIX AF_NETLINK
RestrictNamespaces=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
LockPersonality=yes'
cat > /etc/systemd/system/privos-graphics.service <<EOT
[Unit]
Description=Try whether the graphics card can draw the desktop
After=systemd-udevd.service systemd-udev-trigger.service

[Service]
Type=oneshot
ExecStart=$L/graphics check
TimeoutStartSec=180
$box

[Install]
WantedBy=multi-user.target
EOT
cat > /etc/systemd/system/privos-graphics.socket <<'EOT'
[Unit]
Description=PrivOS graphics: who draws the desktop?

[Socket]
ListenStream=/run/privos/graphics.sock
SocketGroup=seat
SocketMode=0660
Accept=yes
MaxConnections=16

[Install]
WantedBy=sockets.target
EOT
cat > /etc/systemd/system/privos-graphics@.service <<EOT
[Unit]
Description=PrivOS graphics: a desktop starts
CollectMode=inactive-or-failed

[Service]
ExecStart=$L/graphics session
StandardInput=socket
StandardOutput=journal
StandardError=journal
ReadWritePaths=-/boot/grub
$box
EOT
systemctl enable privos-graphics.service privos-graphics.socket
echo "gfxwatch: ok"
