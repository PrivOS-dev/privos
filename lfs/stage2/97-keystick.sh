#!/bin/bash
# Key sticks (docs/INSTALL.md, "The key stick"): what is written on them, and the root side of Settings > Privacy and security > Key of the disk.
# Runs in the chroot, idempotent. The installer uses stick.py, too; what opens the disk at the start is branding/src/privos-unlock.c (55-initramfs.sh).
set -euo pipefail
B=/recipes/branding/keystick; L=/usr/lib/privos/keystick
install -d -m755 $L /var/lib/privos
install -m644 $B/stick.py $L/stick.py
install -m755 $B/keystick $L/keystick
python3 -I -c "import compileall, sys; sys.exit(not compileall.compile_dir(sys.argv[1], quiet=1, invalidation_mode=__import__('py_compile').PycInvalidationMode.UNCHECKED_HASH))" $L
python3 -I -c "import ast, sys; ast.parse(open(sys.argv[1]).read())" $L/keystick

cat > /etc/systemd/system/privos-keystick.socket <<'EOT'
[Unit]
Description=PrivOS key sticks: the settings ask

[Socket]
ListenStream=/run/privos/keystick.sock
SocketGroup=gatewayctl
SocketMode=0660
Accept=yes
MaxConnections=8

[Install]
WantedBy=sockets.target
EOT
# (/run: the locks of cryptsetup and of the device manager; the devices themselves: that is what it is for)
cat > /etc/systemd/system/privos-keystick@.service <<EOT
[Unit]
Description=PrivOS key sticks: one window of the settings
CollectMode=inactive-or-failed

[Service]
ExecStart=$L/keystick session
StandardInput=socket
StandardOutput=socket
StandardError=journal
UMask=0077
CapabilityBoundingSet=CAP_SYS_ADMIN CAP_DAC_OVERRIDE CAP_IPC_LOCK
NoNewPrivileges=yes
PrivateNetwork=yes
PrivateTmp=yes
ProtectHome=yes
ProtectSystem=strict
ReadWritePaths=/run /var/lib/privos
ProtectControlGroups=yes
ProtectKernelModules=yes
ProtectKernelLogs=yes
ProtectClock=yes
ProtectHostname=yes
RestrictAddressFamilies=AF_UNIX AF_NETLINK AF_ALG
RestrictNamespaces=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
LockPersonality=yes
MemoryDenyWriteExecute=yes
EOT
cat > /etc/systemd/system/privos-keystick-gone.service <<EOT
[Unit]
Description=The key stick was pulled out
ConditionPathExists=/var/lib/privos/keystick.json

[Service]
Type=oneshot
ExecStart=$L/keystick gone
TimeoutStartSec=20
EOT
# Only when something should happen then: a stick that opens the disk of this computer gets a mark, and the mark says so when it is gone. (A card reader stays
# when the card is pulled out: that is a "change".)
cat > /etc/udev/rules.d/71-privos-keystick.rules <<EOT
SUBSYSTEM!="block", GOTO="privos_keystick_end"
ENV{DEVTYPE}!="disk", GOTO="privos_keystick_end"
KERNEL!="sd*|mmcblk*", GOTO="privos_keystick_end"
ACTION!="add", IMPORT{db}="PRIVOS_KEY"
ACTION=="remove", ENV{PRIVOS_KEY}=="1", RUN+="/usr/bin/systemctl --no-block start privos-keystick-gone.service"
ACTION=="remove", GOTO="privos_keystick_end"
TEST!="/var/lib/privos/keystick.json", ENV{PRIVOS_KEY}="", GOTO="privos_keystick_end"
PROGRAM=="$L/keystick seen \$devnode", ENV{PRIVOS_KEY}="1", GOTO="privos_keystick_end"
ENV{PRIVOS_KEY}=="1", RUN+="/usr/bin/systemctl --no-block start privos-keystick-gone.service"
ENV{PRIVOS_KEY}=""
LABEL="privos_keystick_end"
EOT
udevadm verify --no-style /etc/udev/rules.d/71-privos-keystick.rules
systemctl enable privos-keystick.socket
echo "keystick: ok"
