#!/bin/bash
# privos vpn (runs in the chroot, idempotent): a WireGuard VPN in front of Tor (branding/vpn: vpn-net makes the rules and the tunnels, it is
# installed by 60-netmode.sh; handler.py is the root side, client.py the user's program `privos-vpn`; Settings > VPN is SetVpn.qml). daita.py makes the
# first tunnel when DAITA is on, with the program that stage3/K-030-gotatun.sh has built.
set -euo pipefail
B=/recipes/branding/vpn
[ -e /usr/lib/privos/rootpw.py ] && [ -x /usr/lib/privos/vpn-net ] || { echo "vpn: 60-netmode.sh and 83-gateway.sh have to run first" >&2; exit 1; }
find "/usr/lib/modules/$(ls /usr/lib/modules | grep -- -privos | tail -n 1)" -name 'wireguard.ko*' | grep -q . || { echo "vpn: this kernel has no WireGuard module" >&2; exit 1; }
install -m755 $B/handler.py /usr/lib/privos/vpn-handler
install -m755 $B/client.py  /usr/bin/privos-vpn
[ -x /usr/lib/privos/privos-daita ] || { echo "vpn: privos-daita is not there (stage3/K-030-gotatun.sh)" >&2; exit 1; }
install -m755 $B/daita.py   /usr/lib/privos/vpn-daita
# (the firewall knows this user by its number: vpn-net and the rules in 60-netmode.sh)
getent group privos-vpn >/dev/null || groupadd -r privos-vpn
getent passwd privos-vpn >/dev/null || useradd -r -u 106 -g privos-vpn -d / -M -s /usr/sbin/nologin -c 'PrivOS VPN with DAITA' privos-vpn
[ "$(id -u privos-vpn)" = 106 ]
rm -f /etc/privos/vpn.conf /etc/privos/vpn-new.key           # settings of a test run do not belong into an image

# only the normal desktop user (group gatewayctl, as for the Gateway panel); not there behind a gateway VM: the handler says so
cat > /etc/systemd/system/privos-vpn.socket <<'EOT'
[Unit]
Description=PrivOS VPN control (group "gatewayctl", used by Settings and privos-vpn)
[Socket]
ListenStream=/run/privos/vpn.sock
SocketGroup=gatewayctl
SocketMode=0660
Accept=yes
MaxConnections=8
[Install]
WantedBy=sockets.target
EOT
cat > /etc/systemd/system/privos-vpn@.service <<'EOT'
[Unit]
Description=PrivOS VPN control request
# a switch that has begun is finished, also when the caller goes away
CollectMode=inactive-or-failed
[Service]
ExecStart=/usr/lib/privos/vpn-handler
StandardInput=socket
StandardOutput=socket
StandardError=journal
TimeoutStartSec=180
NoNewPrivileges=yes
PrivateTmp=yes
ProtectHome=yes
ProtectSystem=strict
ProtectKernelTunables=yes
ProtectControlGroups=yes
# /etc/privos: vpn.conf; /run: the rules, the files of networkd, the keys for it
ReadWritePaths=/etc/privos /run
EOT
cat > /etc/systemd/system/privos-daita.service <<'EOT'
[Unit]
Description=PrivOS VPN: the first tunnel, with DAITA (only when it is switched on)
# its settings: vpn-net writes them, for root only; systemd hands them on
ConditionPathExists=/run/privos-vpn/daita
After=privos-netmode.service systemd-networkd.service
StartLimitIntervalSec=0
[Service]
ExecStart=/usr/lib/privos/vpn-daita
LoadCredential=settings:/run/privos-vpn/daita
User=privos-vpn
RuntimeDirectory=privos-daita
RuntimeDirectoryMode=0750
Restart=always
RestartSec=2
# It talks to a server on the internet, so it has nothing to lose here: no rights, no files, one device (the tunnel, which belongs to its user). The firewall
# lets it speak to that server only, and into the tunnel to the service it asks for DAITA
CapabilityBoundingSet=
NoNewPrivileges=yes
DevicePolicy=closed
DeviceAllow=/dev/net/tun rw
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateIPC=yes
ProtectProc=invisible
ProcSubset=pid
ProtectClock=yes
ProtectHostname=yes
ProtectKernelLogs=yes
ProtectKernelModules=yes
ProtectKernelTunables=yes
ProtectControlGroups=yes
RestrictAddressFamilies=AF_INET AF_INET6
RestrictNamespaces=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
LockPersonality=yes
MemoryDenyWriteExecute=yes
SystemCallArchitectures=native
SystemCallFilter=@system-service
SystemCallFilter=~@privileged @resources
InaccessiblePaths=-/etc/privos -/var/log -/run/dbus
[Install]
WantedBy=multi-user.target
EOT
chmod 644 /etc/systemd/system/privos-vpn.socket /etc/systemd/system/privos-vpn@.service /etc/systemd/system/privos-daita.service
systemctl enable privos-vpn.socket privos-daita.service
echo "vpn: ok"
