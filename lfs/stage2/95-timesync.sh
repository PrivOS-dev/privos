#!/bin/bash
# The clock through Tor (runs in the chroot, idempotent): sets the clock automatically where Tor runs on this computer,
# never over NTP. Design, threat model and limits: branding/clock/DESIGN.md. Needs 91-clock (the root helper it extends).
#   privos-timesync-floor.service  at boot, before Tor: the clock never stays before the image's build date or the last time that
#                                  was verified through a signed Tor consensus
#   privos-timesync.service        the sync itself (standalone mode only; off = AUTO=off in /etc/privos/timesync.conf)
set -euo pipefail
B=/recipes/branding
test -x /usr/sbin/hwclock
test -x /usr/lib/privos/clock-handler
install -d /etc/privos /usr/lib/privos /usr/share/privos
install -Dm755 $B/clock/timesync.py /usr/lib/privos/timesync
python3 -I -c "import ast, sys; ast.parse(open(sys.argv[1]).read())" /usr/lib/privos/timesync

# The shim that lets the throw-away "probe" Tor see an earlier clock than the system's (only that one process, see timeshift.c)
gcc -O2 -Wall -fno-delete-null-pointer-checks -Wno-nonnull-compare -shared -fPIC -o /usr/lib/privos/timeshift.so $B/clock/timeshift.c -ldl
chmod 755 /usr/lib/privos/timeshift.so
test "$(LD_PRELOAD=/usr/lib/privos/timeshift.so PRIVOS_FAKE_TIME=1700000000 date -u +%Y)" = 2023
test "$(date -u +%Y)" != 2023

# The build date (an hour of margin for the build machine's clock): the lowest time the clock is ever allowed to have
now=${SOURCE_DATE_EPOCH:-$(date -u +%s)}
echo $((now - 3600)) > /usr/share/privos/build-epoch
chmod 644 /usr/share/privos/build-epoch

install -Dm644 $B/clock/timesync-sources.conf /usr/share/privos/timesync-sources.conf
python3 -I - <<'EOF'
import importlib.util
from importlib.machinery import SourceFileLoader
l = SourceFileLoader('ts', '/usr/lib/privos/timesync')
m = importlib.util.module_from_spec(importlib.util.spec_from_loader('ts', l))
l.exec_module(m)
srcs, problems = m.parse_sources(open('/usr/share/privos/timesync-sources.conf').read())
assert not problems, problems
assert len({s.pool for s in srcs}) >= 2, 'the starter list needs at least two pools'
print('timesync: %d onion time sources in %d pools (addresses checked, not contacted)' % (len(srcs), len({s.pool for s in srcs})))
EOF

if [ ! -e /etc/privos/timesync.conf ]; then
  cat > /etc/privos/timesync.conf <<'EOT'
# Automatic clock sync through Tor (never NTP). privos-clock auto on|off|default changes the first line.
#   AUTO=auto  on where Tor runs on this computer (standalone mode), off behind the Tor gateway (the gateway has the clock)
#   AUTO=on    the same, but written down (still never behind the gateway)
#   AUTO=off   nothing touches the clock by itself, not even at boot
AUTO=auto
# Time sources for the fine stage: /etc/privos/timesync-sources.conf (replaces /usr/share/privos/timesync-sources.conf).
# Expert settings (all optional, see branding/clock/DESIGN.md): PROBE=off, T_STUCK, SPREAD, MIN_APPLY, CAP_LATER, ...
EOT
fi

cat > /etc/systemd/system/privos-timesync-floor.service <<'EOT'
[Unit]
Description=Clock floor (never before the build date or the last verified time)
DefaultDependencies=no
After=systemd-remount-fs.service
Before=tor.service privos-timesync.service sysinit.target
Conflicts=shutdown.target

[Service]
Type=oneshot
ExecStart=/usr/lib/privos/timesync floor

[Install]
WantedBy=sysinit.target
EOT
cat > /etc/systemd/system/privos-timesync.service <<'EOT'
[Unit]
Description=Clock sync through Tor (never NTP)
After=privos-netmode.service tor.service privos-timesync-floor.service
Wants=privos-netmode.service

[Service]
Type=simple
# standalone mode only, and not with AUTO=off: silently skipped otherwise
ExecCondition=/usr/lib/privos/timesync policy
ExecStart=/usr/lib/privos/timesync daemon
Restart=on-failure
RestartSec=10
NoNewPrivileges=yes
PrivateTmp=yes
ProtectHome=yes
ProtectControlGroups=yes
ProtectKernelModules=yes

[Install]
WantedBy=multi-user.target
EOT
systemctl enable privos-timesync-floor.service privos-timesync.service
echo "timesync: ok (floor $(cat /usr/share/privos/build-epoch), shim built)"
