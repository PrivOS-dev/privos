#!/bin/bash
# Photos from the phone, and files for a friend over Tor (runs in the chroot, idempotent; docs/SHARE.md):
#   /usr/bin/privos-share              phone [FOLDER] | send FILE...   the windows of the shell (PhoneView.qml, SendView.qml) start the same
#   /usr/lib/privos/share/             what speaks with the phone and the friend: as the desktop user, in a box (profile "share") that has one folder, or
#                                      these files, and can open neither a port nor a connection
#   /usr/lib/privos/share-handler      the root side: hands out one listening socket, with a hole in the firewall for the own network, or with an address in the
#                                      Tor network. Both are gone as soon as the window is
#   /usr/share/applications/privos-phone.desktop, the icon   the launcher entry
# Not in the Private session: the guest is not in the group that may ask.
set -euo pipefail
B=/recipes/branding/share
rm -rf /usr/lib/privos/share
install -d -m755 /usr/lib/privos/share
install -m644 $B/*.py $B/*.js $B/phone.html /usr/lib/privos/share/
rm /usr/lib/privos/share/handler.py
install -m755 $B/handler.py /usr/lib/privos/share-handler
install -m755 $B/bin/privos-share /usr/bin/privos-share
install -Dm644 $B/privos-phone.desktop /usr/share/applications/privos-phone.desktop
install -Dm644 $B/privos-phone.svg     /usr/share/icons/hicolor/scalable/apps/privos-phone.svg
update-desktop-database /usr/share/applications

cat > /etc/systemd/system/privos-share.socket <<'EOT'
[Unit]
Description=PrivOS: a door for photos from the phone or files over Tor (group "gatewayctl", used by privos-share)
[Socket]
ListenStream=/run/privos/share.sock
SocketGroup=gatewayctl
SocketMode=0660
Accept=yes
MaxConnections=8
[Install]
WantedBy=sockets.target
EOT
# (the group tor: this way it reaches Tor's control socket, and Tor the socket in RuntimeDirectory, without a capability for that)
cat > /etc/systemd/system/privos-share@.service <<'EOT'
[Unit]
Description=PrivOS: keep a door open as long as its window is
CollectMode=inactive-or-failed
[Service]
ExecStart=/usr/lib/privos/share-handler
StandardInput=socket
StandardOutput=journal
StandardError=journal
Group=tor
RuntimeDirectory=privos-share
RuntimeDirectoryMode=0710
RuntimeDirectoryPreserve=yes
UMask=0077
NoNewPrivileges=yes
CapabilityBoundingSet=CAP_NET_ADMIN
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectKernelLogs=yes
ProtectControlGroups=yes
ProtectClock=yes
ProtectHostname=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_NETLINK
RestrictNamespaces=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
LockPersonality=yes
MemoryDenyWriteExecute=yes
SystemCallArchitectures=native
SystemCallFilter=@system-service
SystemCallFilter=~@privileged @resources
SystemCallFilter=@chown
SystemCallErrorNumber=EPERM
TasksMax=16
EOT
chmod 644 /etc/systemd/system/privos-share.socket /etc/systemd/system/privos-share@.service
systemctl enable privos-share.socket
systemd-analyze verify /etc/systemd/system/privos-share.socket 2>&1 | { grep -i "share" || true; }

for f in /usr/lib/privos/share/*.py /usr/lib/privos/share-handler /usr/bin/privos-share; do
  python3 -I -c "import ast, sys; ast.parse(open(sys.argv[1]).read())" "$f"
done
grep -q 'set lan_open' /usr/share/privos/nft-standalone.conf || { echo "share: the firewall has no place for the hole (60-netmode)" >&2; exit 1; }
test -z "$(find /usr/lib/privos/share /usr/lib/privos/share-handler /usr/bin/privos-share -perm /7022 -print)"       # no setuid, nobody else writes
privos-box check --best-effort share > /dev/null
# the encryption of the page works with the system's OpenSSL, and the QR code can be drawn
python3 -I - <<'EOT'
import sys
sys.path[:0] = ['/usr/lib/privos/share', '/usr/lib/privos/files']
import phone, seal, send
from privos_files.qr import encode
s = seal.seal(b'k' * 32, b'n' * 12, b'photo')
assert seal.unseal(b'k' * 32, b'n' * 12, s) == b'photo' and len(encode('http://192.168.100.100:65535/abcdefgh#' + 'k' * 43)) > 20
EOT
find /usr/lib/privos/share -name __pycache__ -prune -exec rm -r {} +
echo "share: ok"
