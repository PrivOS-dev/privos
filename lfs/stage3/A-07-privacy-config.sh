#!/bin/bash
# PKG:
# Tor + Firewall-Killswitch (Standalone-Modus: alles geht durch den lokalen Tor)
install -d -m755 /etc/tor
cat > /etc/tor/torrc <<EOT
DataDirectory /var/lib/tor
Log notice stderr
SafeLogging 1
AvoidDiskWrites 1
ClientUseIPv6 0
VirtualAddrNetworkIPv4 10.192.0.0/10
AutomapHostsOnResolve 1
SocksPort 127.0.0.1:9050 IsolateClientAddr IsolateSOCKSAuth IsolateDestAddr IsolateDestPort
TransPort 127.0.0.1:9040 IsolateClientAddr
DNSPort 127.0.0.1:5353
ControlSocket /run/tor/control GroupWritable RelaxDirModeCheck
%include /etc/tor/torrc.d/*.conf
EOT
install -d -m755 /etc/tor/torrc.d
cat > /etc/nftables.conf <<'EOT'
#!/usr/sbin/nft -f
# PrivOS Killswitch (Standalone): nur der Tor-Prozess (uid 105) darf nach draussen.
# Alles andere wird durch Tor umgeleitet; was nicht umleitbar ist (UDP, ICMP, ...), wird verworfen.
flush ruleset
table inet privos {
  chain input {
    type filter hook input priority 0; policy drop;
    iif lo accept
    ct state established,related accept
    udp sport 67 udp dport 68 accept
  }
  chain output {
    type filter hook output priority 0; policy drop;
    oif lo accept
    ip daddr 127.0.0.0/8 accept   # umgeleiteter Verkehr (oif ist im Hook noch die alte NIC)
    meta skuid 105 accept
    udp sport 68 udp dport 67 accept
    ct state established,related accept
    counter
    limit rate 5/minute log prefix "privos-drop: "
  }
  chain forward { type filter hook forward priority 0; policy drop; }
}
table ip privos_nat {
  chain output {
    type nat hook output priority -100; policy accept;
    meta skuid 105 return
    udp dport 53 counter redirect to :5353
    oif lo return
    tcp flags & (fin|syn|rst|ack) == syn counter redirect to :9040
  }
}
EOT
cat > /etc/systemd/system/privos-firewall.service <<'EOT'
[Unit]
Description=PrivOS firewall / Tor killswitch
DefaultDependencies=no
Before=network-pre.target
Wants=network-pre.target
Conflicts=shutdown.target
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/nft -f /etc/nftables.conf
ExecStop=/usr/sbin/nft flush ruleset
[Install]
WantedBy=sysinit.target
EOT
cat > /etc/systemd/system/tor.service <<'EOT'
[Unit]
Description=Tor
After=network-online.target privos-firewall.service
Wants=network-online.target
Requires=privos-firewall.service
[Service]
Type=simple
User=tor
RuntimeDirectory=tor
RuntimeDirectoryMode=0750
ExecStart=/usr/bin/tor -f /etc/tor/torrc
Restart=on-failure
NoNewPrivileges=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectSystem=strict
ProtectHome=yes
ReadWritePaths=/var/lib/tor
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictAddressFamilies=AF_INET AF_UNIX
RestrictNamespaces=yes
SystemCallFilter=@system-service
MemoryDenyWriteExecute=yes
CapabilityBoundingSet=
[Install]
WantedBy=multi-user.target
EOT
systemctl enable privos-firewall.service tor.service
# 'systemd-networkd-wait-online' ist maskiert -> network-online.target ist sofort erreicht
