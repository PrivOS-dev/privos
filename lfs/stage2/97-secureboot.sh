#!/bin/bash
# Secure Boot with own keys (docs/INSTALL.md, "Secure Boot"): the library, the program for the terminal, and the root side of Settings > Privacy and security.
# Runs in the chroot, idempotent. GRUB for it is stage3/L-040-grub-secureboot.sh; its menu is branding/install/grub.cfg.in.
set -euo pipefail
B=/recipes/branding/secureboot; L=/usr/lib/privos/secureboot
[ -x /usr/lib/systemd/systemd-sbsign ] || { echo "secureboot: systemd was built without systemd-sbsign" >&2; exit 1; }
install -d -m755 $L
install -m644 $B/secureboot.py $L/secureboot.py
install -m755 $B/privos-secureboot /usr/sbin/privos-secureboot
python3 -I -c "import compileall, sys; sys.exit(not compileall.compile_dir(sys.argv[1], quiet=1, invalidation_mode=__import__('py_compile').PycInvalidationMode.UNCHECKED_HASH))" $L
python3 -I -c "import ast, sys; ast.parse(open(sys.argv[1]).read())" /usr/sbin/privos-secureboot
# every part of GRUB that the signed one takes along is there
python3 -I - <<'PYEOF'
import os, sys
sys.path.insert(0, '/usr/lib/privos/secureboot')
import secureboot
missing = [m for m in secureboot.MODULES if not os.path.exists('/usr/lib/grub/x86_64-efi/%s.mod' % m)]
sys.exit('secureboot: GRUB has no ' + ', '.join(missing) if missing else 0)
PYEOF

cat > /etc/systemd/system/privos-secureboot.socket <<'EOT'
[Unit]
Description=PrivOS Secure Boot: the settings ask

[Socket]
ListenStream=/run/privos/secureboot.sock
SocketGroup=gatewayctl
SocketMode=0660
Accept=yes
MaxConnections=4

[Install]
WantedBy=sockets.target
EOT
# (/run: root's password counts wrong answers there, and the lock against privos-update. The variables of the UEFI are in /sys, and protected against rm -rf:
# to change one takes CAP_LINUX_IMMUTABLE. The EFI partition is mounted here if it is not)
cat > /etc/systemd/system/privos-secureboot@.service <<'EOT'
[Unit]
Description=PrivOS Secure Boot: one window of the settings
CollectMode=inactive-or-failed
RequiresMountsFor=/boot

[Service]
ExecStart=/usr/sbin/privos-secureboot session
StandardInput=socket
StandardOutput=socket
StandardError=journal
UMask=0077
CapabilityBoundingSet=CAP_SYS_ADMIN CAP_DAC_OVERRIDE CAP_FOWNER CAP_LINUX_IMMUTABLE
NoNewPrivileges=yes
PrivateNetwork=yes
PrivateTmp=yes
ProtectHome=yes
ProtectSystem=strict
ReadWritePaths=/run /var/lib/privos /boot
ProtectControlGroups=yes
ProtectKernelModules=yes
ProtectKernelLogs=yes
ProtectClock=yes
ProtectHostname=yes
RestrictAddressFamilies=AF_UNIX
RestrictNamespaces=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
LockPersonality=yes
MemoryDenyWriteExecute=yes
EOT
systemctl enable privos-secureboot.socket
echo "secureboot: ok"
