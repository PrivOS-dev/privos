#!/bin/bash
# Set up the network modes gateway/standalone (see stage2/netmode.sh). Runs in the chroot, idempotent.
set -euo pipefail
install -d /etc/privos /usr/lib/privos /usr/share/privos
# Standalone rules (kill switch). /usr/lib/privos/vpn-net makes the rules of the moment from this template: lines that end in #VPN are only there
# when a VPN runs in front of Tor, lines that end in #NOVPN only when none does, lines that end in #DNS only when the VPN has a name server.
cat > /usr/share/privos/nft-standalone.conf <<'EOT'
#!/usr/sbin/nft -f
# PrivOS kill switch (standalone mode): only the Tor process (uid 105) may go out.
# Everything else is redirected into Tor; what cannot be redirected (UDP, ICMP, ...) is refused.
#
# With a VPN in front of Tor (privos-vpn) even Tor gets out only through its tunnel "vpn0", and nothing but the encrypted packets of that tunnel
# (the mark 0x5056) leaves through the network card. Several servers in a row are tunnels in tunnels (vpn1, vpn2 ... and the last one is vpn0): the packets of
# each (the marks 0x5102 ...) go into the one before it and nowhere else. With DAITA the first tunnel belongs to a program, the user privos-vpn (uid 106).
#
# Apps: every app of the desktop runs in a control group of its own (branding/apps: privos-run, apps-handler). The handler puts the groups into
# these sets, as /etc/privos/apps.conf says. An app in app_vpn uses the VPN instead of Tor (its packets get the mark 0x5001): the tunnel or nothing.
# An app in app_blocked has no internet. app_mark gives every connection the number of its app, for the net watcher; the highest bit of it
# says that it was opened as an app that uses the VPN.
flush ruleset
table inet privos {
  set app_vpn { type cgroupsv2; }
  set app_blocked { type cgroupsv2; }
  map app_mark { type cgroupsv2 : mark; }
  # The only thing that ever comes in: photos from the phone, while the window for them is open (branding/share). One port of one address, for the
  # addresses of the own local network. share-handler puts it in; it is gone by itself a minute after the last time it did.
  set lan_open { type ifname . ipv4_addr . ipv4_addr . inet_service; flags interval, timeout; }
  chain input {
    type filter hook input priority 0; policy drop;
    iif lo accept
    ct state established,related accept
    udp sport 67 udp dport 68 accept
    iifname . ip saddr . ip daddr . tcp dport @lan_open accept
  }
  chain apps {
    type route hook output priority -150; policy accept;
    meta mark { 0x5056, 0x5102-0x51ff } ct mark set 0x40000002 return   #VPN
    meta skuid 106 ct mark set 0x40000002 return   #DAITA
    meta skuid 105 ct direction original ct mark set 0x40000001
    meta skuid 105 return
    ct mark 0 ct mark set socket cgroupv2 level 2 map @app_mark
    socket cgroupv2 level 2 @app_vpn meta mark set 0x5001
  }
  chain output {
    type filter hook output priority 0; policy drop;
    @VPN_TUNNELS@   #VPN
    socket cgroupv2 level 2 @app_blocked jump app_blocked
    meta mark 0x5001 goto app_vpn
    oif lo accept
    ct mark & 0x80000000 != 0 socket cgroupv2 level 2 != @app_vpn jump refuse   # the app used the VPN until just now: its connections end
    ip daddr 127.0.0.0/8 accept   # redirected traffic (in this hook oif is still the old NIC)
    meta skuid 105 accept   #NOVPN
    oifname "vpn0" meta skuid 105 accept   #VPN
    udp sport 68 udp dport 67 accept
    oifname . ip daddr . ip saddr . tcp sport @lan_open ct state established ct direction reply accept
    ct state established,related accept   #NOVPN
    oifname "vpn0" ct state established,related accept   #VPN
    counter
    limit rate 5/minute log prefix "privos-drop: "
  }
  # an app that uses the VPN (where its packets really leave is checked once more in the chain "last")
  chain app_vpn {
    ip daddr 127.0.0.0/8 tcp dport 9040 jump refuse   # a connection through Tor from before it was switched
    oif lo accept
    ip daddr 127.0.0.0/8 accept
    ip daddr @VPN_DNS@ meta l4proto { tcp, udp } th dport 53 accept   #DNS
    ip daddr { 0.0.0.0/8, 10.0.0.0/8, 100.64.0.0/10, 169.254.0.0/16, 172.16.0.0/12, 192.168.0.0/16, 224.0.0.0/3 } counter jump refuse
    meta nfproto ipv4 accept   #VPN
    counter jump refuse
  }
  # an app without internet: it may speak to itself inside this computer, but not to Tor
  chain app_blocked {
    oif lo tcp dport { 53, 9040, 9050, 9150 } jump refuse
    oif lo udp dport { 53, 5353 } jump refuse
    oif lo accept
    counter jump refuse
  }
  chain refuse {
    meta l4proto tcp reject with tcp reset
    meta nfproto ipv4 reject
    drop
  }
  chain last {
    type filter hook postrouting priority 300; policy accept;
    meta mark 0x5001 oifname != { "lo", "vpn0" } counter drop
    ct mark & 0x80000000 != 0 oifname != { "lo", "vpn0" } counter drop
    meta mark 0x5102-0x51ff oifname != "vpn*" counter drop   #VPN
    meta mark 0x5001 oifname "vpn0" ip saddr != @VPN_ADDRESS@ counter drop   #VPN
  }
  chain forward { type filter hook forward priority 0; policy drop; }
}
table ip privos_nat {
  chain output {
    type nat hook output priority -100; policy accept;
    meta mark { 0x5056, 0x5102-0x51ff } return   #VPN
    meta skuid 106 return   #DAITA
    meta skuid 105 return
    meta mark 0x5001 meta l4proto { tcp, udp } th dport 53 counter dnat to @VPN_DNS@   #DNS
    meta mark 0x5001 udp dport 53 counter redirect to :5353   #NODNS
    meta mark 0x5001 return
    udp dport 53 counter redirect to :5353
    oif lo return
    tcp flags & (fin|syn|rst|ack) == syn counter redirect to :9040
  }
  chain postrouting {
    type nat hook postrouting priority 100; policy accept;
    # (a name lookup comes from 127.0.0.1; a program can also have chosen the address of the network card)
    meta mark 0x5001 oifname "vpn0" ip saddr != @VPN_ADDRESS@ snat to @VPN_ADDRESS@   #VPN
  }
}
EOT
cat > /etc/nftables.conf <<'EOT'
# Generated at every boot by /usr/lib/privos/netmode into /run/privos/nftables.conf;
# privos-firewall.service loads that file. Standalone rules: /usr/share/privos/nft-standalone.conf
EOT
cat > /etc/privos/netmode.conf <<'EOT'
# PrivOS network mode.  auto = gateway if a NIC with the MAC GW_MAC exists (tor-vm-kit), otherwise standalone.
MODE=auto
# tor-vm-kit: tor0 (the only way out, through the Tor gateway) and ssh0 (SSH from the host only, no internet)
GW_MAC=52:54:00:7a:00:0b
GW_IP=10.152.152.10
TOR_ADDR=10.152.152.11/18
SSH_MAC=52:54:00:7a:00:0c
SSH_ADDR=10.0.2.15/24
SSH_HOST=10.0.2.2
EOT
install -m755 /recipes/stage2/netmode.sh /usr/lib/privos/netmode
install -m755 /recipes/branding/vpn/vpn-net /usr/lib/privos/vpn-net
# Fail-closed: very early in the boot everything except lo is blocked. If anything after that fails
# (netmode, rule set), it stays that way - and networkd does not even start without the firewall (see below).
cat > /usr/share/privos/nft-lockdown.conf <<'EOT'
flush ruleset
table inet privos {
  chain input {
    type filter hook input priority 0; policy drop;
    iif lo accept
    ct state established,related accept
  }
  chain output {
    type filter hook output priority 0; policy drop;
    oif lo accept
    ct state established,related accept
  }
  chain forward { type filter hook forward priority 0; policy drop; }
}
EOT
cat > /etc/systemd/system/privos-lockdown.service <<'EOT'
[Unit]
Description=PrivOS lockdown (everything blocked until the real firewall is loaded)
DefaultDependencies=no
Before=privos-netmode.service privos-firewall.service network-pre.target sysinit.target
Conflicts=shutdown.target
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/nft -f /usr/share/privos/nft-lockdown.conf
[Install]
WantedBy=sysinit.target
EOT
cat > /etc/systemd/system/privos-netmode.service <<'EOT'
[Unit]
Description=PrivOS network mode (gateway or standalone)
DefaultDependencies=no
After=systemd-udevd.service privos-lockdown.service
Requires=privos-lockdown.service
Before=privos-firewall.service systemd-networkd.service network-pre.target tor.service
Wants=network-pre.target
Conflicts=shutdown.target
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/lib/privos/netmode
[Install]
WantedBy=sysinit.target
EOT
install -d /etc/systemd/system/privos-firewall.service.d /etc/systemd/system/tor.service.d
cat > /etc/systemd/system/privos-firewall.service.d/netmode.conf <<'EOT'
[Unit]
Requires=privos-netmode.service
After=privos-netmode.service
[Service]
ExecStart=
ExecStart=/usr/sbin/nft -f /run/privos/nftables.conf
EOT
cat > /etc/systemd/system/tor.service.d/netmode.conf <<'EOT'
[Unit]
Requires=privos-netmode.service
After=privos-netmode.service
[Service]
# in gateway mode Tor runs in the gateway VM: silently skip this service
ExecCondition=/bin/sh -c 'test "$(cat /run/privos/mode)" = standalone'
EOT
# --- is Tor connected? A small program asks Tor and writes the answer where the desktop user may read it (/run/privos-tor/state):
# the bar shows green only when Tor has a connection (branding/tor/torstate.c). It sees the network of the computer, because it has to
# notice that the cable is out (Tor itself does not, for many minutes), but it cannot use it: only local and netlink sockets.
install -d /usr/lib/privos
gcc -std=gnu11 -O2 -Wall -Wextra -D_FORTIFY_SOURCE=3 -fstack-protector-strong -fcf-protection -fPIE -pie -Wl,-z,relro,-z,now -s \
  -o /usr/lib/privos/torstate /recipes/branding/tor/torstate.c
chmod 755 /usr/lib/privos/torstate
cat > /etc/systemd/system/privos-torstate.service <<'EOT'
[Unit]
Description=PrivOS: tell the desktop whether Tor is connected
# starts, stops and restarts together with Tor
BindsTo=tor.service
PartOf=tor.service
After=tor.service
[Service]
Type=exec
User=tor
Group=tor
ExecCondition=/bin/sh -c 'test "$(cat /run/privos/mode)" = standalone'
ExecStart=/usr/lib/privos/torstate /run/tor/control /run/privos-tor/state
RuntimeDirectory=privos-tor
RuntimeDirectoryMode=0755
Restart=on-failure
RestartSec=2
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
RestrictAddressFamilies=AF_UNIX AF_NETLINK
RestrictNamespaces=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
LockPersonality=yes
MemoryDenyWriteExecute=yes
SystemCallArchitectures=native
SystemCallFilter=@system-service
MemoryMax=16M
TasksMax=4
[Install]
WantedBy=tor.service
EOT
install -d /etc/systemd/system/systemd-networkd.service.d
cat > /etc/systemd/system/systemd-networkd.service.d/privos-firewall.conf <<'EOT'
[Unit]
# No network without a loaded firewall (fail-closed): if privos-firewall fails, networkd does not start
Requires=privos-firewall.service
After=privos-firewall.service
EOT
systemctl enable privos-lockdown.service privos-netmode.service privos-torstate.service
echo "netmode: ok"
