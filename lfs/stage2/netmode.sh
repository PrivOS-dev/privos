#!/bin/sh
# PrivOS network mode - runs at every boot, before the firewall, the network and Tor start.
#   gateway    : a NIC with the MAC GW_MAC exists (tor-vm-kit) -> static IPs, default route + DNS only through the
#                Tor gateway; the firewall lets only TCP and DNS-to-the-gateway out of that NIC; no local Tor.
#   standalone : otherwise -> DHCP, local Tor with a transparent proxy + kill switch (rules from nft-standalone.conf), and the
#                VPN in front of Tor when there is one (/etc/privos/vpn.conf; vpn-net makes rules and tunnel).
# Settings: /etc/privos/netmode.conf   (MODE=auto|gateway|standalone)
# The firewall rules name NICs by index (oif/iif), never by name: udev renames NICs after this script ran
# (eth1 -> enp0s3), so a name in the rules would match nothing. networkd finds the NICs by MAC.
set -eu
. /etc/privos/netmode.conf
RUN=/run/privos; NET=/run/systemd/network
mkdir -p "$RUN" "$NET"

# Index of the NIC with this MAC: 0 = index on stdout, 1 = no such NIC, 2 = found, but just being renamed
nic_ix_once() {
  hit=1
  for d in /sys/class/net/*; do
    [ "$(cat "$d/address" 2>/dev/null)" = "$1" ] || continue
    hit=2
    cat "$d/ifindex" 2>/dev/null && return 0
  done
  return $hit
}
nic_ix() {
  n=0
  while :; do
    rc=0; ix=$(nic_ix_once "$1") || rc=$?
    [ "$rc" = 0 ] && { echo "$ix"; return 0; }
    [ "$rc" = 2 ] && [ "$n" -lt 30 ] || return 1      # retry only if the NIC was there (rename in progress)
    n=$((n + 1)); sleep 0.1
  done
}

# virtio-net shows up shortly after udev: wait up to 10 s for any NIC, then wait for renames to finish
i=0
while [ "$i" -lt 100 ] && [ -z "$(ls /sys/class/net | grep -v '^lo$' || true)" ]; do sleep 0.1; i=$((i + 1)); done
udevadm settle --timeout=10 2>/dev/null || true

mode=$MODE
if [ "$mode" = auto ]; then
  if nic_ix "$GW_MAC" >/dev/null; then mode=gateway; else mode=standalone; fi
fi
echo "$mode" > "$RUN/mode"
rm -f "$NET"/10-privos-*.network "$NET"/20-privos-vpn.* "$RUN/vpn"

if [ "$mode" = gateway ]; then
  tor0=$(nic_ix "$GW_MAC") || { echo "netmode: gateway NIC $GW_MAC is missing" >&2; exit 1; }
  ssh0=$(nic_ix "$SSH_MAC" || true)
  cat > "$NET/10-privos-tor0.network" <<EOT
[Match]
MACAddress=$GW_MAC

[Network]
Address=$TOR_ADDR
Gateway=$GW_IP
DHCP=no
IPv6AcceptRA=no
LinkLocalAddressing=no
EOT
  if [ -n "$ssh0" ]; then
    cat > "$NET/10-privos-ssh0.network" <<EOT
[Match]
MACAddress=$SSH_MAC

[Network]
Address=$SSH_ADDR
DHCP=no
IPv6AcceptRA=no
LinkLocalAddressing=no
EOT
    touch "$RUN/ssh-ok"      # sshd.socket (stage2/78-tools.sh) starts only when this file exists
  fi
  printf 'nameserver %s\n' "$GW_IP" > /etc/resolv.conf
  {
    echo 'flush ruleset'
    echo 'table inet privos {'
    echo '  chain input {'
    echo '    type filter hook input priority 0; policy drop;'
    echo '    iif lo accept'
    echo '    ct state established,related accept'
    [ -n "$ssh0" ] && echo "    iif $ssh0 ip saddr $SSH_HOST tcp dport 22 accept"
    echo '  }'
    echo '  chain output {'
    echo '    type filter hook output priority 0; policy drop;'
    echo '    oif lo accept'
    echo '    ct state established,related accept'
    echo "    oif $tor0 meta l4proto tcp accept"
    echo "    oif $tor0 ip daddr $GW_IP udp dport 53 accept"
    echo '    counter'
    echo '    limit rate 5/minute log prefix "privos-drop: "'
    echo '  }'
    echo '  chain forward { type filter hook forward priority 0; policy drop; }'
    echo '}'
  } > "$RUN/nftables.conf"
else
  printf 'nameserver 127.0.0.1\n' > /etc/resolv.conf
  /usr/lib/privos/vpn-net network
  /usr/lib/privos/vpn-net rules > "$RUN/nftables.conf"
fi
echo "netmode: $mode"
