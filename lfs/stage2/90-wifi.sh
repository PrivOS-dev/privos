#!/bin/bash
# Wi-Fi (runs in the chroot, idempotent): iwd joins the networks, systemd-networkd does the DHCP like for a cable, and the desktop
# user controls it through a small root helper (like the power menu) because there is no polkit: the helper takes JSON requests on
# /run/privos/wifi.sock from the group "wifictl", checks them, and is the only one that writes passwords (/var/lib/iwd, mode 600).
set -euo pipefail
B=/recipes/branding
getent group wifictl >/dev/null || groupadd -r wifictl
if getent passwd user >/dev/null; then usermod -aG wifictl user; fi

install -Dm755 $B/wifi/handler.py /usr/lib/privos/wifi-handler
install -Dm755 $B/wifi/client.py  /usr/bin/privos-wifi
for f in /usr/lib/privos/wifi-handler /usr/bin/privos-wifi; do python3 -I -c "import ast, sys; ast.parse(open(sys.argv[1]).read())" $f; done

# iwd: it only joins networks (EnableNetworkConfiguration=false: systemd-networkd does the addresses, see 20-config.sh: wl*).
# AddressRandomization=network: a made-up hardware address per network (the same one every time for the same network), so the
# address of the laptop does not follow it from café to café.
install -d -m755 /etc/iwd
cat > /etc/iwd/main.conf <<'EOT'
[General]
EnableNetworkConfiguration=false
AddressRandomization=network
EOT
sed -i 's/^Name=en\* eth\*$/Name=en* eth* wl*/' /etc/systemd/network/20-dhcp.network
grep -q '^Name=en\* eth\* wl\*$' /etc/systemd/network/20-dhcp.network

# iwd does not run on computers without Wi-Fi: udev starts it when the first wireless device appears (also a USB dongle later);
# whoever talks to it on the bus (D-Bus activation) starts it too.
install -d -m755 /etc/udev/rules.d
cat > /etc/udev/rules.d/80-privos-wifi.rules <<'EOT'
SUBSYSTEM=="ieee80211", ACTION=="add", TAG+="systemd", ENV{SYSTEMD_WANTS}+="iwd.service"
EOT
test -e /usr/lib/systemd/system/iwd.service

cat > /etc/systemd/system/privos-wifi.socket <<'EOT'
[Unit]
Description=Wi-Fi requests from the desktop (group "wifictl")

[Socket]
ListenStream=/run/privos/wifi.sock
SocketGroup=wifictl
SocketMode=0660
Accept=yes
MaxConnections=4

[Install]
WantedBy=sockets.target
EOT
cat > /etc/systemd/system/privos-wifi@.service <<'EOT'
[Unit]
Description=Wi-Fi request

[Service]
ExecStart=/usr/lib/privos/wifi-handler
StandardInput=socket
StandardOutput=socket
StandardError=journal
RuntimeMaxSec=90
EOT
systemctl enable privos-wifi.socket
echo "wifi: ok (group wifictl: $(getent group wifictl | cut -d: -f4), iwd $(/usr/libexec/iwd --version 2>/dev/null || echo ?))"
