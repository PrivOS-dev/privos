#!/bin/bash
# When the memory is full (runs in the chroot, idempotent):
#   privos-memguard    ends the program that has eaten it, before the whole computer stands still for minutes (branding/src/privos-memguard.c)
#   OOMPolicy          a program that the kernel or privos-memguard has ended takes nothing else along. systemd's own rule would end the whole unit it is in,
#                      and that is the desktop with everything in it: the start screen, the login and the session are one unit (getty@tty1)
set -euo pipefail
L=/usr/lib/privos
gcc -std=gnu11 -O2 -Wall -Wextra -Werror -D_FORTIFY_SOURCE=3 -fstack-protector-strong -fcf-protection -fPIE -pie -Wl,-z,relro,-z,now -s \
    -o $L/privos-memguard /recipes/branding/src/privos-memguard.c
for u in getty@ serial-getty@ sshd@; do
  install -d /etc/systemd/system/$u.service.d
  printf '# (stage2/97-memguard.sh)\n[Service]\nOOMPolicy=continue\n' > /etc/systemd/system/$u.service.d/memory.conf
done
cat > /etc/systemd/system/privos-memguard.service <<'EOT'
[Unit]
Description=Ends the program that has eaten the memory, before the computer stands still
ConditionPathExists=!/etc/privos/no-memguard
StartLimitIntervalSec=0

[Service]
Type=simple
ExecStart=/usr/lib/privos/privos-memguard
Restart=always
RestartSec=2
Nice=-20
OOMScoreAdjust=-1000
LimitMEMLOCK=infinity
CapabilityBoundingSet=CAP_KILL CAP_CHOWN CAP_IPC_LOCK CAP_SYS_RESOURCE
NoNewPrivileges=yes
PrivateNetwork=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectHome=yes
ProtectSystem=strict
ReadWritePaths=-/run/privos
ProtectControlGroups=yes
ProtectKernelModules=yes
ProtectKernelTunables=yes
ProtectKernelLogs=yes
ProtectClock=yes
ProtectHostname=yes
RestrictAddressFamilies=none
RestrictNamespaces=yes
RestrictRealtime=yes
LockPersonality=yes
MemoryDenyWriteExecute=yes
SystemCallArchitectures=native
SystemCallFilter=@system-service process_mrelease

[Install]
WantedBy=multi-user.target
EOT
install -d /etc/systemd/system/multi-user.target.wants
ln -sf ../privos-memguard.service /etc/systemd/system/multi-user.target.wants/privos-memguard.service
$L/privos-memguard --look >/dev/null
echo "memguard: ok"
