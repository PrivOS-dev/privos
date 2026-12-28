#!/bin/bash
# Compressed RAM swap (zram) as a service (runs in the chroot, idempotent).
set -euo pipefail
install -d /usr/lib/privos
install -m755 /recipes/stage2/zram.sh /usr/lib/privos/zram
cat > /etc/systemd/system/privos-zram.service <<'EOT'
[Unit]
Description=Compressed RAM swap (zram)
DefaultDependencies=no
Before=swap.target shutdown.target
Conflicts=shutdown.target
ConditionPathExists=/sys/block/zram0
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/lib/privos/zram start
ExecStop=/usr/lib/privos/zram stop
[Install]
WantedBy=swap.target
EOT
systemctl enable privos-zram.service
echo "zram: ok"
