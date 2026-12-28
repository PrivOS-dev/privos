#!/bin/bash
# privos-start (runs in the chroot, idempotent): the loading screen, the first-start setup and the
# Desktop / Terminal / Gateway menu on tty1 (branding/ui). They replace the plain text login on tty1;
# any problem falls back to it (see privos-start).
set -euo pipefail
B=/recipes/branding
install -d -m755 /usr/lib/privos/ui /usr/share/privos/ui /var/lib/privos
install -m644 $B/ui/fbui.py $B/ui/start.py $B/ui/main.py $B/ui/install_ui.py /usr/lib/privos/ui/
install -m755 $B/ui/privos-start /usr/lib/privos/ui/privos-start
install -m644 $B/ui/data/glyphs.bin $B/ui/data/logo-*.bin /usr/share/privos/ui/
python3 -m compileall -q /usr/lib/privos/ui || true

# tty1: the start screen instead of agetty. It starts early (before sysinit.target) so the loading screen is
# up while the system boots; "Terminal" and every failure exec agetty from inside the same unit.
install -d /etc/systemd/system/getty@tty1.service.d
cat > /etc/systemd/system/getty@tty1.service.d/start.conf <<'EOC'
[Unit]
DefaultDependencies=no
After=
Before=sysinit.target shutdown.target
Conflicts=shutdown.target
StartLimitIntervalSec=0
[Service]
Type=simple
ExecStart=
ExecStart=/usr/lib/privos/ui/privos-start
Restart=always
RestartSec=1
StandardError=journal
EOC
# pulled in by sysinit.target: the stock unit is only started by getty.target, which comes much later
systemctl add-wants sysinit.target getty@tty1.service

# The loading screen ends when the boot is done (Type=idle: after the other start jobs, at most 5 s later)
cat > /etc/systemd/system/privos-boot-done.service <<'EOC'
[Unit]
Description=PrivOS: boot finished (ends the loading screen)
[Service]
Type=idle
RemainAfterExit=yes
ExecStart=/usr/bin/sh -c 'mkdir -p /run/privos && : > /run/privos/boot-done'
[Install]
WantedBy=multi-user.target
EOC
systemctl enable privos-boot-done.service
echo "start: ok"
