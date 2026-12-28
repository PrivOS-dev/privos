#!/bin/bash
# Hardware tools (runs in the chroot, idempotent):
#   privos-hwinfo  what hardware does this computer have, which driver took it, what is missing (a report that is safe to share)
#   privos-flash   write an image to a USB stick, check it, make the stick ready to boot (also works on any other Linux with Python)
set -euo pipefail
B=/recipes/branding
install -Dm755 $B/bin/privos-hwinfo /usr/bin/privos-hwinfo
install -Dm755 $B/bin/privos-flash  /usr/bin/privos-flash
for t in privos-hwinfo privos-flash; do
  python3 -I -c "import ast, sys; ast.parse(open(sys.argv[1]).read())" /usr/bin/$t
done
[ -s /usr/share/hwdata/pci.ids ] || echo "hwtools: WARNING: /usr/share/hwdata/pci.ids is missing (the report shows ids instead of names)" >&2
# A snapshot at every boot, made as root (only root may read the kernel messages) and kept in RAM (/run): privos-hwinfo run by a normal user
# takes the kernel part from it. Nothing is stored on disk and nothing is sent anywhere. "touch /etc/privos/no-hwinfo" turns it off.
install -d /etc/systemd/system/multi-user.target.wants
cat > /etc/systemd/system/privos-hwinfo.service <<'EOT'
[Unit]
Description=Hardware snapshot for privos-hwinfo (kept in RAM)
After=multi-user.target
ConditionPathExists=!/etc/privos/no-hwinfo

[Service]
Type=oneshot
ExecStartPre=/usr/bin/sleep 10
ExecStart=/usr/bin/privos-hwinfo --snapshot
Nice=15
IOSchedulingClass=idle
NoNewPrivileges=yes
PrivateNetwork=yes
ProtectHome=yes
ProtectSystem=strict
ReadWritePaths=/run/privos

[Install]
WantedBy=multi-user.target
EOT
ln -sf ../privos-hwinfo.service /etc/systemd/system/multi-user.target.wants/privos-hwinfo.service
echo "hwtools: ok"
