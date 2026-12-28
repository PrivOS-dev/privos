#!/bin/bash
# "Hardware Spoof" (docs/HARDWARE-SPOOF.md): programs are told other hardware than the one that is there, when the owner wants that (Settings > Hardware
# Spoof; off until then). Runs in the chroot, idempotent. The kernel side is stage2/kernel-spoof.patch.
#   spoof            the root side: hands the values to the kernel at every start, answers the settings
#   hwlook           asks the processor and the graphics card themselves
#   privos-hardware  what programs are told now
set -euo pipefail
B=/recipes/branding; L=/usr/lib/privos
C='gcc -std=gnu11 -O2 -Wall -Wextra -Werror -D_FORTIFY_SOURCE=3 -fstack-protector-strong -fcf-protection -fPIE -pie -Wl,-z,relro,-z,now -s'
$C -o $L/hwlook $B/src/hwlook.c -lEGL -lGLESv2 -lgbm -ldl
install -Dm755 $B/spoof/spoof $L/spoof
install -d -m755 $L/spooflib /var/lib/privos
install -m644 $B/spoof/look.py $B/spoof/parts.py $L/spooflib/
python3 -I -c "import compileall, sys; sys.exit(not compileall.compile_dir(sys.argv[1], quiet=1, invalidation_mode=__import__('py_compile').PycInvalidationMode.UNCHECKED_HASH))" $L/spooflib
install -Dm755 $B/bin/privos-hardware /usr/bin/privos-hardware
for f in $L/spoof /usr/bin/privos-hardware; do python3 -I -c "import ast, sys; ast.parse(open(sys.argv[1]).read())" $f; done
$L/hwlook | python3 -I -c 'import json, sys; assert json.load(sys.stdin)["cpu"]'

# OpenGL and Vulkan (Mesa) read this file, and ~/.drirc after it. It is only there when another card is told.
ln -sfn /run/privos/drirc /etc/drirc
# The device manager writes down what the firmware says about the memory modules, for everybody to read, with their serial numbers. Nobody here needs that.
install -d /etc/udev/rules.d
ln -sfn /dev/null /etc/udev/rules.d/70-memory.rules

cat > /etc/systemd/system/privos-spoof.service <<EOT
[Unit]
Description=Hardware Spoof: what programs are told about this computer
DefaultDependencies=no
ConditionPathExists=/var/lib/privos/spoof.json
RequiresMountsFor=/var/lib/privos
After=systemd-remount-fs.service
Before=systemd-udevd.service systemd-udev-trigger.service systemd-networkd.service privos-zram.service sysinit.target shutdown.target
Conflicts=shutdown.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=$L/spoof load
TimeoutStartSec=30
CapabilityBoundingSet=CAP_SYS_ADMIN CAP_DAC_OVERRIDE CAP_FOWNER CAP_CHOWN
NoNewPrivileges=yes
RestrictAddressFamilies=AF_UNIX
RestrictNamespaces=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
LockPersonality=yes
MemoryDenyWriteExecute=yes

[Install]
WantedBy=sysinit.target
EOT
cat > /etc/systemd/system/privos-spoof-settled.service <<EOT
[Unit]
Description=Hardware Spoof: this start has got through
ConditionPathExists=/var/lib/privos/spoof-trying
After=multi-user.target privos-start.service

[Service]
Type=oneshot
ExecStart=$L/spoof settled
NoNewPrivileges=yes
PrivateNetwork=yes
ProtectSystem=strict
ReadWritePaths=/var/lib/privos

[Install]
WantedBy=multi-user.target
EOT
cat > /etc/systemd/system/privos-spoof.socket <<'EOT'
[Unit]
Description=PrivOS Hardware Spoof: the settings ask

[Socket]
ListenStream=/run/privos/spoof.sock
SocketGroup=gatewayctl
SocketMode=0660
Accept=yes
MaxConnections=8

[Install]
WantedBy=sockets.target
EOT
# (the program that asks the graphics card runs as nobody and needs whatever a driver needs: no filter for system calls here)
cat > /etc/systemd/system/privos-spoof@.service <<EOT
[Unit]
Description=PrivOS Hardware Spoof: one window of the settings
CollectMode=inactive-or-failed

[Service]
ExecStart=$L/spoof session
StandardInput=socket
StandardOutput=socket
StandardError=journal
CapabilityBoundingSet=CAP_SETUID CAP_SETGID CAP_KILL CAP_DAC_OVERRIDE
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
LockPersonality=yes
EOT
systemctl enable privos-spoof.service privos-spoof-settled.service privos-spoof.socket
echo "spoof: ok"
