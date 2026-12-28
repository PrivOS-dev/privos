#!/bin/bash
# privos-update (branding/update, see DESIGN.md there): puts a newer PrivOS over the installed one and keeps a way back.
# Runs in the chroot, idempotent. The list of this version's /etc is written at the very end, by `stage2.sh stage`.
set -euo pipefail
R=/recipes/branding/update
install -m755 $R/privos-update /usr/sbin/privos-update
ln -sf ../sbin/privos-update /usr/bin/privos-update                  # (a user may ask and download, and has only /usr/bin in the path)
rm -rf /usr/share/privos/etc-lists
install -d /usr/share/privos/etc-lists
install -m644 $R/etc-lists/[0-9]* /usr/share/privos/etc-lists/       # versions that were handed out before there was privos-update
cat > /etc/systemd/system/privos-update.service <<'EOT'
[Unit]
Description=PrivOS: there are two versions on this disk (home folders at the start, settings at the end)
ConditionPathIsDirectory=/.privos-other
RequiresMountsFor=/boot /home
Before=privos-boot-done.service
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/privos-update started
ExecStop=/usr/sbin/privos-update settle
TimeoutStartSec=60
PrivateNetwork=yes
[Install]
WantedBy=multi-user.target
EOT
cat > /etc/systemd/system/privos-update-keep.service <<'EOT'
[Unit]
Description=PrivOS: once somebody has logged in, this version is the one that starts from now on
ConditionPathIsDirectory=/.privos-other
RequiresMountsFor=/boot
After=privos-update.service
StartLimitIntervalSec=0
[Service]
Type=oneshot
ExecStart=/usr/sbin/privos-update keep
TimeoutStartSec=60
PrivateNetwork=yes
[Install]
WantedBy=multi-user.target
EOT
# (systemd knows nothing of logins here, because it is built without PAM; every login, on the start screen too, is in this file)
cat > /etc/systemd/system/privos-update-keep.path <<'EOT'
[Unit]
Description=PrivOS: look for a login while there are two versions on this disk
ConditionPathIsDirectory=/.privos-other
[Path]
PathChanged=/run/utmp
[Install]
WantedBy=multi-user.target
EOT

# ---- `privos-update check | get` and Settings > Updates. Three parts: the socket that the desktop user may ask (root's side, no network), the
# download (a user of its own without rights, sees nothing but its folder and the network, which is Tor), and root's `privos-update` again.
getent group privos-update >/dev/null || groupadd -r privos-update
getent passwd privos-update >/dev/null || useradd -r -g privos-update -d /var/lib/privos-update -M -s /usr/sbin/nologin -c 'PrivOS update downloads' privos-update
getent group pkgctl >/dev/null || { echo "update: 92-pkg.sh has to run first (group pkgctl)" >&2; exit 1; }
install -m755 $R/fetch.py /usr/lib/privos/update-fetch
install -m644 $R/download.py /usr/lib/privos/download.py              # (what it has in common with zenup-net)
rm -rf /var/lib/privos-update
install -d -m755 /var/lib/privos-update
install -d -m755 -o privos-update -g privos-update /var/lib/privos-update/in
# where the releases are, and the key that signs them: only there once the maintainer has made them (tools/release.py key)
for f in update.conf release.pem; do
  rm -f /usr/share/privos/$f
  if [ -e $R/$f ]; then install -m644 $R/$f /usr/share/privos/$f; fi
done
cat > /etc/systemd/system/privos-update-ask.socket <<'EOT'
[Unit]
Description=PrivOS updates (group "pkgctl", used by Settings and privos-update)
[Socket]
ListenStream=/run/privos/update.sock
SocketGroup=pkgctl
SocketMode=0660
Accept=yes
MaxConnections=8
[Install]
WantedBy=sockets.target
EOT
cat > /etc/systemd/system/privos-update-ask@.service <<'EOT'
[Unit]
Description=PrivOS updates: a request
CollectMode=inactive-or-failed
[Service]
# (it puts a new system on the disk, so its view of the disk is not restricted; it has no network)
ExecStart=/usr/sbin/privos-update serve
StandardInput=socket
StandardOutput=journal
StandardError=journal
PrivateNetwork=yes
NoNewPrivileges=yes
RestrictAddressFamilies=AF_UNIX AF_NETLINK
SystemCallArchitectures=native
EOT
cat > /etc/systemd/system/privos-update-fetch@.service <<'EOT'
[Unit]
Description=PrivOS updates: the download (%i)
[Service]
Type=oneshot
User=privos-update
Group=privos-update
ExecStart=/usr/lib/privos/update-fetch %i
TimeoutStartSec=infinity
RuntimeDirectory=privos-update
RuntimeDirectoryPreserve=yes
UMask=0022
Nice=5
NoNewPrivileges=yes
CapabilityBoundingSet=
PrivateTmp=yes
PrivateDevices=yes
ProtectSystem=strict
ReadWritePaths=/var/lib/privos-update/in
ProtectHome=yes
ProtectProc=invisible
ProtectClock=yes
ProtectHostname=yes
ProtectKernelLogs=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictAddressFamilies=AF_INET AF_UNIX
RestrictNamespaces=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
LockPersonality=yes
MemoryDenyWriteExecute=yes
SystemCallArchitectures=native
SystemCallFilter=@system-service
TasksMax=16
EOT
install -d /etc/systemd/system/privos-update-fetch@check.service.d
printf '[Service]\nTimeoutStartSec=200\n' > /etc/systemd/system/privos-update-fetch@check.service.d/limit.conf
chmod 644 /etc/systemd/system/privos-update*.service /etc/systemd/system/privos-update*.path /etc/systemd/system/privos-update*.socket /etc/systemd/system/privos-update-fetch@check.service.d/limit.conf
systemctl enable privos-update.service privos-update-keep.service privos-update-keep.path privos-update-ask.socket
echo "update: ok"
