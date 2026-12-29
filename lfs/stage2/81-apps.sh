#!/bin/bash
# privos apps (runs in the chroot, idempotent): every app of the desktop runs in a control group of its own, so that the firewall, the net watcher and
# the app lock know which app something belongs to (branding/apps: privos-run starts an app, handler.py is the root side, watch.py the net watcher,
# client.py the user's program `privos-net`; Settings > Apps is SetApps.qml). The rules themselves are in 60-netmode.sh.
set -euo pipefail
B=/recipes/branding/apps
install -d -m755 /usr/lib/privos /etc/privos
# static, and it asks the root side before it reads anything: see the head of the file
gcc -std=gnu11 -O2 -Wall -Wextra -D_FORTIFY_SOURCE=3 -fstack-protector-strong -fcf-protection -static -Wl,-z,relro,-z,now,-z,noexecstack -s -o /usr/bin/privos-run $B/privos-run.c
chmod 755 /usr/bin/privos-run
install -m755 $B/handler.py /usr/lib/privos/apps-handler
install -m644 $B/watch.py   /usr/lib/privos/apps_watch.py
install -m755 $B/client.py  /usr/bin/privos-net
install -D -m755 /recipes/branding/flatpak/run /usr/lib/privos/bin/flatpak
# A part that an app starts through Flatpak's portal (Spawn) belongs to the app, too: without this it would run outside its group, and "no internet" would not hold for it.
portal=/usr/share/dbus-1/services/org.freedesktop.portal.Flatpak.service
sed -i 's|^Exec=.*|Exec=/usr/bin/env FLATPAK=/usr/lib/privos/bin/flatpak /usr/libexec/flatpak-portal|' $portal
grep -q '^Exec=/usr/bin/env FLATPAK=/usr/lib/privos/bin/flatpak ' $portal && test -x /usr/libexec/flatpak-portal
if [ ! -e /etc/privos/apps.conf ]; then
  printf '# What the apps of the desktop may do in the network (Settings > Apps, the net watcher, privos-net). Not listed: through Tor.\n' > /etc/privos/apps.conf
  chmod 644 /etc/privos/apps.conf
fi

# the bytes of every connection are counted, for the net watcher (nothing is stored: a connection that is over is gone)
printf '# the net watcher (privos-net watch) shows how much an app sends\nnet.netfilter.nf_conntrack_acct = 1\n' > /etc/sysctl.d/85-privos-apps.conf

cat > /etc/systemd/system/privosapps.slice <<'EOT'
[Unit]
Description=The apps of the desktop, each one in a group of its own (privos-run)
EOT
cat > /etc/systemd/system/privos-apps.socket <<'EOT'
[Unit]
Description=PrivOS apps: start them in groups, and what they may do in the network (group "gatewayctl", used by privos-run, Settings and privos-net)
[Socket]
ListenStream=/run/privos/apps.sock
SocketGroup=gatewayctl
SocketMode=0660
Accept=yes
MaxConnections=64
[Install]
WantedBy=sockets.target
EOT
cat > /etc/systemd/system/privos-apps@.service <<'EOT'
[Unit]
Description=PrivOS apps request
CollectMode=inactive-or-failed
[Service]
ExecStart=/usr/lib/privos/apps-handler
StandardInput=socket
StandardOutput=socket
StandardError=journal
NoNewPrivileges=yes
PrivateTmp=yes
ProtectHome=yes
ProtectSystem=strict
ProtectKernelTunables=yes
ProtectControlGroups=yes
# /etc/privos: apps.conf; /run/privos: the brake of the password check
ReadWritePaths=/etc/privos /run/privos
# the firewall, reading names along for the net watcher, looking at the program that asks, and Tor's control file
CapabilityBoundingSet=CAP_NET_ADMIN CAP_NET_RAW CAP_SYS_PTRACE CAP_DAC_READ_SEARCH CAP_DAC_OVERRIDE
RestrictAddressFamilies=AF_UNIX AF_NETLINK AF_PACKET AF_INET
RestrictNamespaces=yes
LockPersonality=yes
SystemCallArchitectures=native
EOT
chmod 644 /etc/systemd/system/privosapps.slice /etc/systemd/system/privos-apps.socket /etc/systemd/system/privos-apps@.service /etc/sysctl.d/85-privos-apps.conf
systemctl enable privos-apps.socket
rm -f /usr/bin/privos-direct /usr/lib/privos/direct-* /etc/privos/direct-apps.conf /etc/systemd/system/privos-direct* /etc/systemd/system/sockets.target.wants/privos-direct.socket
python3 -I - <<'EOT'
import ast
for f in ('/usr/lib/privos/apps-handler', '/usr/lib/privos/apps_watch.py', '/usr/bin/privos-net'):
    ast.parse(open(f, encoding='utf-8').read(), f)
EOT
[ "$(PRIVOS_APP='' /usr/bin/privos-run test.app -- /usr/bin/sh -c 'echo $PRIVOS_APP')" = test.app ]
echo "apps: ok"
