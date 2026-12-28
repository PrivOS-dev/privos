#!/bin/bash
# The clock (runs in the chroot, idempotent): setting the time, the time zone of the whole system and how the hardware clock is kept
# is root's work. The desktop user does it through a root helper on a systemd socket (like the power menu: group "power"):
# /run/privos/clock.sock, JSON requests, strict checks (see branding/clock/handler.py).
set -euo pipefail
B=/recipes/branding
getent group power >/dev/null || groupadd -r power
if getent passwd user >/dev/null; then usermod -aG power user; fi
install -Dm755 $B/clock/handler.py /usr/lib/privos/clock-handler
install -Dm755 $B/clock/client.py  /usr/bin/privos-clock
for f in /usr/lib/privos/clock-handler /usr/bin/privos-clock; do python3 -I -c "import ast, sys; ast.parse(open(sys.argv[1]).read())" $f; done
test -x /usr/sbin/hwclock

cat > /etc/systemd/system/privos-clock.socket <<'EOT'
[Unit]
Description=Clock requests from the desktop (group "power")

[Socket]
ListenStream=/run/privos/clock.sock
SocketGroup=power
SocketMode=0660
Accept=yes
MaxConnections=2

[Install]
WantedBy=sockets.target
EOT
cat > /etc/systemd/system/privos-clock@.service <<'EOT'
[Unit]
Description=Clock request

[Service]
ExecStart=/usr/lib/privos/clock-handler
StandardInput=socket
StandardOutput=socket
StandardError=journal
RuntimeMaxSec=30
EOT
systemctl enable privos-clock.socket
echo "clock: ok (group power: $(getent group power | cut -d: -f4))"
