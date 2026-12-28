#!/bin/bash
# privos vpn (runs in the chroot, idempotent): a WireGuard VPN in front of Tor (branding/vpn: vpn-net makes the rules and the tunnel, it is
# installed by 60-netmode.sh; handler.py is the root side, client.py the user's program `privos-vpn`; Settings > VPN is SetVpn.qml).
set -euo pipefail
B=/recipes/branding/vpn
[ -e /usr/lib/privos/rootpw.py ] && [ -x /usr/lib/privos/vpn-net ] || { echo "vpn: 60-netmode.sh and 83-gateway.sh have to run first" >&2; exit 1; }
find "/usr/lib/modules/$(ls /usr/lib/modules | grep -- -privos | tail -n 1)" -name 'wireguard.ko*' | grep -q . || { echo "vpn: this kernel has no WireGuard module" >&2; exit 1; }
install -m755 $B/handler.py /usr/lib/privos/vpn-handler
install -m755 $B/client.py  /usr/bin/privos-vpn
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
chmod 644 /etc/systemd/system/privos-vpn.socket /etc/systemd/system/privos-vpn@.service
systemctl enable privos-vpn.socket
echo "vpn: ok"
