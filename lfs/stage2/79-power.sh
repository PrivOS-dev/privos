#!/bin/bash
# Power menu support (runs in the chroot, idempotent): the desktop user may shut down / restart the VM through a
# systemd socket that only the group "power" can reach.
set -euo pipefail
getent group power >/dev/null || groupadd -r power
if getent passwd user >/dev/null; then usermod -aG power user; fi
install -Dm755 /recipes/stage2/power.sh /usr/lib/privos/power-handler
install -Dm755 /recipes/branding/bin/privos-power /usr/bin/privos-power
python3 -I -c "import ast, sys; ast.parse(open(sys.argv[1]).read())" /usr/bin/privos-power
cat > /etc/systemd/system/privos-power.socket <<'EOT'
[Unit]
Description=Power requests from the desktop (group "power")

[Socket]
ListenStream=/run/privos/power.sock
SocketGroup=power
SocketMode=0660
Accept=yes
MaxConnections=2

[Install]
WantedBy=sockets.target
EOT
cat > /etc/systemd/system/privos-power@.service <<'EOT'
[Unit]
Description=Power request

[Service]
ExecStart=/usr/lib/privos/power-handler
StandardInput=socket
StandardOutput=null
TimeoutStartSec=10
EOT
systemctl enable privos-power.socket
echo "power: ok (group power: $(getent group power | cut -d: -f4))"
