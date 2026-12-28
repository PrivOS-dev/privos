#!/bin/bash
# The disk image grows with its disk (see stage2/growfs.sh). Runs in the chroot, idempotent.
set -euo pipefail
install -d /usr/lib/privos /etc/privos
install -m755 /recipes/stage2/growfs.sh /usr/lib/privos/growfs
: > /etc/privos/growfs          # marker: only the preinstalled image grows; the installer leaves it out
cat > /etc/systemd/system/privos-growfs.service <<'EOT'
[Unit]
Description=Grow root partition and filesystem to the size of the disk
ConditionPathExists=/etc/privos/growfs
After=local-fs.target
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/lib/privos/growfs
[Install]
WantedBy=multi-user.target
EOT
systemctl enable privos-growfs.service
echo "growfs: ok"
