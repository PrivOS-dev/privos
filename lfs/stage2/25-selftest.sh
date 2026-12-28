#!/bin/bash
# Selbsttest-Unit: nur aktiv, wenn auf der Kernel-Kommandozeile "privos.selftest" steht.
set -euo pipefail
install -d /usr/lib/privos
rm -f /usr/local/sbin/privos-selftest      # /usr/local belongs to the user: nothing of a version is in it (privos-update)
cat > /usr/lib/privos/selftest <<'EOT'
#!/bin/bash
echo "=== PRIVOS-SELFTEST START ==="
uname -a
echo "--- state: $(systemctl is-system-running 2>&1)"
echo "--- failed units:"; systemctl --failed --no-legend --plain | cat
echo "--- boot:"; systemd-analyze 2>&1 | head -2
echo "--- mem:"; free -m | sed -n 1,2p
for i in $(seq 1 30); do ip -4 -br a show scope global | grep -q . && break; sleep 1; done
echo "--- net:"; ip -br a
echo "--- sysctl:"; for k in net.ipv6.conf.all.disable_ipv6 kernel.io_uring_disabled kernel.kptr_restrict kernel.yama.ptrace_scope; do echo "$k=$(cat /proc/sys/${k//.//} 2>/dev/null)"; done
echo "--- firewall:"; nft list tables 2>&1
if systemctl is-enabled tor.service >/dev/null 2>&1; then
  echo "--- tor: warte auf Bootstrap (max 120s)"
  for i in $(seq 1 60); do
    journalctl -u tor --no-pager 2>/dev/null | grep -q 'Bootstrapped 100%' && { echo "tor: bootstrapped"; break; }
    sleep 2
  done
  journalctl -u tor --no-pager 2>/dev/null | grep -E 'Bootstrapped|error|warn' | tail -3
  echo "--- dns:"; getent hosts check.torproject.org || echo "DNS fehlgeschlagen"
  echo "--- tor check:"; curl -sS --max-time 60 https://check.torproject.org/api/ip 2>&1 || echo "kein Tor-Zugang"
  echo "--- debug:"; ss -ltn | grep -E '9040|9050|5353' || echo "keine Tor-Ports offen"
  nft list ruleset | grep -E 'counter|redirect'
  echo "--- socks:"; curl -sS --max-time 40 --socks5-hostname 127.0.0.1:9050 https://check.torproject.org/api/ip 2>&1 || echo "socks fehlgeschlagen"
  echo; journalctl -u tor --no-pager | grep -v Bootstrapped | tail -8
  dmesg | grep privos-drop | tail -5
  echo; echo "--- leak check (UDP/direkt muss scheitern):"; timeout 5 ping -c1 1.1.1.1 >/dev/null 2>&1 && echo "LEAK: ping ging durch" || echo "ok: ping blockiert"
fi
echo "=== PRIVOS-SELFTEST END ==="
systemctl poweroff
EOT
chmod 755 /usr/lib/privos/selftest
cat > /etc/systemd/system/privos-selftest.service <<'EOT'
[Unit]
Description=PrivOS selftest (nur mit privos.selftest auf der Kernel-Kommandozeile)
ConditionKernelCommandLine=privos.selftest
After=multi-user.target tor.service systemd-networkd.service
[Service]
Type=oneshot
StandardOutput=journal+console
StandardError=journal+console
ExecStart=/usr/lib/privos/selftest
[Install]
WantedBy=multi-user.target
EOT
systemctl enable privos-selftest.service
