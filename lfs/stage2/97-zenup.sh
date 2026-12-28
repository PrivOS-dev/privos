#!/bin/bash
# New versions of the browser without a new PrivOS (branding/zenup; docs/UPDATE.md, "The browser and the apps"). Runs in the chroot, idempotent.
set -euo pipefail
B=/recipes/branding/zenup
[ -x /usr/lib/zen/zen-bin ] && [ -e /usr/lib/privos/download.py ] || { echo "zenup: 93-browser.sh and 97-update.sh have to run first" >&2; exit 1; }
getent group privos-zen >/dev/null || groupadd -r privos-zen
getent passwd privos-zen >/dev/null || useradd -r -g privos-zen -d /var/lib/privos-zen -M -s /usr/sbin/nologin -c 'PrivOS browser downloads' privos-zen
install -m755 $B/zenup /usr/lib/privos/zenup
install -m755 $B/net.py /usr/lib/privos/zenup-net
install -m755 $B/try.py /usr/lib/privos/zenup-try
install -m755 $B/zen-switch /usr/lib/privos/zen-switch
rm -rf /var/lib/privos-zen
install -d -m755 /var/lib/privos-zen

U=/etc/systemd/system
# ---- root's side. No sandbox that would give it a view of the disk of its own: what it puts in place has to be seen by everybody. It has no network.
unit() {   # name, description, arguments, more lines for [Service]
  printf '[Unit]\nDescription=PrivOS: %s\nRequiresMountsFor=/var/lib/privos-zen\n[Service]\nExecStart=/usr/lib/privos/zenup %s\nNoNewPrivileges=yes\nRestrictAddressFamilies=AF_UNIX\nIPAddressDeny=any\nSystemCallArchitectures=native\nLockPersonality=yes\n%s\n' \
    "$2" "$3" "$4" > "$U/$1"
}
unit privos-zen.service 'the newest browser on this disk is the one that is used' boot $'Type=oneshot\nRemainAfterExit=yes\nTimeoutStartSec=60'
sed -i 's/^\[Service\]$/Before=privos-boot-done.service\n[Service]/' $U/privos-zen.service
printf '[Install]\nWantedBy=multi-user.target\n' >> $U/privos-zen.service
unit privos-zenup.service 'a newer browser? (about once a day)' due $'Type=oneshot\nTimeoutStartSec=infinity\nNice=5'
unit privos-zenup-now.service 'a newer browser? (somebody has asked)' now $'Type=oneshot\nTimeoutStartSec=infinity\nNice=5'
unit privos-zenup-ask@.service 'the browser, as Settings asks' session $'StandardInput=socket\nStandardOutput=journal\nStandardError=journal'
unit privos-zenup-switch@.service 'the browser starts, and a newer one waits' switch $'StandardInput=socket\nStandardOutput=journal\nStandardError=journal\nTimeoutStartSec=30'
for n in ask switch; do sed -i 's/^RequiresMountsFor=.*/&\nCollectMode=inactive-or-failed/' "$U/privos-zenup-$n@.service"; done
cat > $U/privos-zenup.timer <<'EOT'
[Unit]
Description=PrivOS: is it time to look for a newer browser?
[Timer]
OnBootSec=6min
OnUnitInactiveSec=30min
[Install]
WantedBy=timers.target
EOT
cat > $U/privos-zenup-ask.socket <<'EOT'
[Unit]
Description=PrivOS: new versions of the browser (group "gatewayctl", used by Settings)
[Socket]
ListenStream=/run/privos/zenup.sock
SocketGroup=gatewayctl
SocketMode=0660
Accept=yes
MaxConnections=8
[Install]
WantedBy=sockets.target
EOT
# Everybody may connect here, the guest of the Private session too: nothing is read, and all that can happen is that the version that waits is put in place
cat > $U/privos-zenup-switch.socket <<'EOT'
[Unit]
Description=PrivOS: a browser is about to start (used by /usr/bin/zen)
[Socket]
ListenStream=/run/privos/zen-switch.sock
SocketMode=0666
Accept=yes
MaxConnections=8
[Install]
WantedBy=sockets.target
EOT

# ---- the user without rights: asks and loads (through Tor, like everybody), unpacks, tries. He sees the system, his folder, and nobody's files
caged() {   # name, description, command, more lines for [Service]
  cat > "$U/$1" <<EOT
[Unit]
Description=PrivOS: $2
[Service]
Type=oneshot
User=privos-zen
Group=privos-zen
ExecStart=$3
UMask=0022
NoNewPrivileges=yes
CapabilityBoundingSet=
PrivateTmp=yes
PrivateDevices=yes
ProtectSystem=strict
ProtectHome=yes
ProtectProc=invisible
ProtectClock=yes
ProtectHostname=yes
ProtectKernelLogs=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
LockPersonality=yes
SystemCallArchitectures=native
$4
EOT
}
STRICT=$'ReadWritePaths=/var/lib/privos-zen/in\nRuntimeDirectory=privos-zenup\nRuntimeDirectoryPreserve=yes\nRestrictNamespaces=yes\nMemoryDenyWriteExecute=yes\nSystemCallFilter=@system-service\nTasksMax=16'
caged privos-zenup-look.service 'the browser: what is the newest version?' '/usr/lib/privos/zenup-net look' "$STRICT"$'\nRestrictAddressFamilies=AF_INET AF_UNIX\nTimeoutStartSec=300'
caged privos-zenup-get.service 'the browser: the download' '/usr/lib/privos/zenup-net get' "$STRICT"$'\nRestrictAddressFamilies=AF_INET AF_UNIX\nTimeoutStartSec=infinity\nNice=5'
caged privos-zenup-unpack.service 'the browser: unpacking' '/usr/lib/privos/zenup-net unpack' "$STRICT"$'\nPrivateNetwork=yes\nRestrictAddressFamilies=AF_UNIX\nTimeoutStartSec=1200\nNice=15'
# (the browser makes its own sandbox out of namespaces, and it compiles what a page brings: no RestrictNamespaces, no MemoryDenyWriteExecute here)
caged privos-zenup-try.service 'the browser: does the new version run, with the settings of PrivOS?' '/usr/lib/privos/zenup-try' \
  $'BindReadOnlyPaths=/var/lib/privos-zen/new:/usr/lib/zen\nPrivateNetwork=yes\nRestrictAddressFamilies=AF_INET AF_UNIX AF_NETLINK\nRuntimeDirectory=privos-zentry\nRuntimeDirectoryMode=0700\nEnvironment=HOME=/run/privos-zentry\nTimeoutStartSec=200\nNice=5'
systemd-analyze verify --man=no $U/privos-zen.service $U/privos-zenup.timer $U/privos-zenup-now.service $U/privos-zenup-{look,get,unpack}.service $U/privos-zenup-{ask,switch}.socket 2>&1 | grep -i 'zen' || true
systemctl enable privos-zen.service privos-zenup.timer privos-zenup-ask.socket privos-zenup-switch.socket
echo "zenup: ok"
