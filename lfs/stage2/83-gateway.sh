#!/bin/bash
# privos gateway (runs in the chroot, idempotent): the "Gateway" entry of the start screen = the desktop with the Tor control centre.
# Root side: branding/gateway/{role,handler,client,torctl}.py. Desktop side: branding/shell/Gateway*.qml (installed by 40-session.sh).
set -euo pipefail
B=/recipes/branding
getent group gatewayctl >/dev/null || groupadd -r gatewayctl
if getent passwd user >/dev/null; then usermod -aG gatewayctl user; fi

install -d -m755 /usr/lib/privos /etc/tor/torrc.d
install -m644 $B/gateway/torctl.py  /usr/lib/privos/torctl.py
install -m644 $B/gateway/rootpw.py  /usr/lib/privos/rootpw.py
install -m755 $B/gateway/role.py    /usr/lib/privos/role
install -m755 $B/gateway/handler.py /usr/lib/privos/gateway-handler
install -m755 $B/gateway/client.py  /usr/lib/privos/gateway-client

# Tor reads the saved bridges from /etc/tor/torrc.d (a glob that matches nothing is fine for Tor; a missing file would not be)
grep -q 'torrc.d' /etc/tor/torrc || printf '\n%%include /etc/tor/torrc.d/*.conf\n' >> /etc/tor/torrc
rm -f /etc/privos/gateway.conf

# the wallpaper of the Gateway desktop (hyprland.lua picks it when /run/privos/role says gateway)
if ls $B/wallpaper-gateway-*.png >/dev/null 2>&1; then
  install -dm755 /usr/share/backgrounds/privos
  install -m644 $B/wallpaper-gateway-*.png /usr/share/backgrounds/privos/
  ln -sf wallpaper-gateway-2560x1440.png /usr/share/backgrounds/privos/gateway.png
fi

cat > /etc/systemd/system/privos-gateway.socket <<'EOC'
[Unit]
Description=PrivOS Gateway control (group "gatewayctl", used by the Gateway desktop panel)

[Socket]
ListenStream=/run/privos/gateway.sock
SocketGroup=gatewayctl
SocketMode=0660
Accept=yes
MaxConnections=8

[Install]
WantedBy=sockets.target
EOC
cat > /etc/systemd/system/privos-gateway@.service <<'EOC'
[Unit]
Description=PrivOS Gateway control request

[Service]
ExecStart=/usr/lib/privos/gateway-handler
StandardInput=socket
StandardOutput=socket
StandardError=journal
TimeoutStartSec=60
NoNewPrivileges=yes
PrivateTmp=yes
ProtectHome=yes
ProtectSystem=strict
# torrc.d: the saved bridges, /run/privos: state
ReadWritePaths=/etc/tor/torrc.d /run/privos
EOC
systemctl enable privos-gateway.socket
echo "gateway: ok (group gatewayctl: $(getent group gatewayctl | cut -d: -f4))"
