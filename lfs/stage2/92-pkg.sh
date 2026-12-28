#!/bin/bash
# The package manager privos-pkg (runs in the chroot, idempotent). There is no sudo and no polkit on PrivOS, so installing software is
# done by a small root helper on a systemd socket (like the power menu, Wi-Fi and the clock): /run/privos/pkg.sock, group "pkgctl",
# and it asks for ROOT's password first. A root login (su -) runs the tool directly. Nothing here is setuid. See docs/PACKAGES.md.
#   program   /usr/lib/privos/pkg/privos_pkg/*.py   /usr/bin/privos-pkg (alias: pkg)   helper: /usr/lib/privos/pkg/handler.py
#   state     /var/lib/privos/pkg  (database, journal, lists of the repositories)       trust: /etc/privos/pkg/trusted/*.pub
#   software  /opt/NAME  (+ links in /usr/local, never over a file of the base system)
# No signing key is shipped: whoever uses the tool adds the public key of the people they trust (privos-pkg key add FILE.pub).
set -euo pipefail
B=/recipes/branding
P=$B/pkg
LIB=/usr/lib/privos/pkg

# --- the program: modules (compiled once, checked by hash: the helper starts a new Python for every connection) and the entry points
rm -rf "$LIB"
install -d -m755 "$LIB/privos_pkg"
for f in "$P"/privos_pkg/*.py; do install -m644 "$f" "$LIB/privos_pkg/"; done
install -m755 "$P/handler.py"   "$LIB/handler.py"
install -Dm755 "$B/bin/privos-pkg" /usr/bin/privos-pkg
ln -sfn privos-pkg /usr/bin/pkg
for f in "$LIB/handler.py" /usr/bin/privos-pkg "$LIB"/privos_pkg/*.py; do python3 -I -c "import ast, sys; ast.parse(open(sys.argv[1]).read())" "$f"; done
python3 -I -m compileall -q -f --invalidation-mode checked-hash "$LIB"
python3 -I -c "import sys; sys.path.insert(0, '$LIB'); from privos_pkg import auth, build, cli, client, core, repo, server, store"
chmod -R go-w "$LIB"

# --- the German texts (a catalog of its own: privos-pkg). Every text of the program must have one (msgcmp fails otherwise).
install -d /usr/share/locale/de/LC_MESSAGES
msgfmt --check --check-format -o /usr/share/locale/de/LC_MESSAGES/privos-pkg.mo "$P/de.po"
xgettext -L Python -k_ -kN_ --from-code=UTF-8 --no-location --msgid-bugs-address=none@example.invalid -o /tmp/privos-pkg.pot "$LIB"/privos_pkg/*.py
msgcmp "$P/de.po" /tmp/privos-pkg.pot
rm -f /tmp/privos-pkg.pot

# --- who may ask the helper: the group pkgctl (the helper looks at the account behind the connection as well: root and "user" only)
getent group pkgctl >/dev/null || groupadd -r pkgctl
if getent passwd user >/dev/null; then usermod -aG pkgctl user; fi

# --- folders: software goes into /opt, its commands are linked into /usr/local (never into /usr/bin: the base system stays as it is)
install -d -m755 /opt /usr/local/bin /usr/local/sbin /usr/local/lib /usr/local/share
install -d -m755 /var/lib/privos /var/lib/privos/pkg /var/lib/privos/pkg/db /var/lib/privos/pkg/index
install -d -m700 /var/lib/privos/pkg/tmp /var/lib/privos/pkg/cache
install -d -m755 /etc/privos /etc/privos/pkg /etc/privos/pkg/trusted
[ -e /etc/privos/pkg/repos.conf ] || install -m644 /dev/null /etc/privos/pkg/repos.conf

# --- the commands in /usr/local/bin must be found: the login PATH gets /usr/local at the END (a package can never hide a system program)
sed -i -e 's|^ENV_SUPATH[[:space:]].*|ENV_SUPATH\tPATH=/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin|' \
       -e 's|^ENV_PATH[[:space:]].*|ENV_PATH\tPATH=/usr/bin:/usr/local/bin|' /etc/login.defs
grep -q '^ENV_PATH[[:space:]]*PATH=/usr/bin:/usr/local/bin$' /etc/login.defs
grep -q '^ENV_SUPATH[[:space:]]*PATH=/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin$' /etc/login.defs

# --- the helper: one copy per connection, as root, in a sandbox: it may write only where packages and their state live, and it has no
# network at all (it never downloads: the command of the user does, and hands the file over; a package's own code is never run)
cat > /etc/systemd/system/privos-pkg.socket <<'EOT'
[Unit]
Description=Package manager requests from the desktop (group "pkgctl")

[Socket]
ListenStream=/run/privos/pkg.sock
SocketGroup=pkgctl
SocketMode=0660
Accept=yes
MaxConnections=3

[Install]
WantedBy=sockets.target
EOT
cat > /etc/systemd/system/privos-pkg@.service <<'EOT'
[Unit]
Description=Package manager request (root helper)

[Service]
ExecStart=/usr/lib/privos/pkg/handler.py
StandardInput=socket
StandardOutput=socket
StandardError=journal
RuntimeMaxSec=1800
LimitCORE=0
TasksMax=16
MemoryMax=1G
ProtectSystem=strict
ReadWritePaths=/opt /usr/local /var/lib/privos/pkg /run/privos /etc/privos/pkg
ProtectHome=yes
PrivateTmp=yes
PrivateNetwork=yes
NoNewPrivileges=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
EOT
systemctl enable privos-pkg.socket

# --- self-test of the whole chain with a key that exists only for this test: make a package, trust the key, install, verify, remove
T=$(mktemp -d /tmp/pkg-selftest.XXXXXX)
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/root/usr/local/bin" "$T/root/opt" "$T/root/etc" "$T/src/bin"
printf '#!/bin/sh\necho ok\n' > "$T/src/bin/selftest"
chmod 755 "$T/src/bin/selftest"
privos-pkg make-key "$T/k.pem" > /dev/null
privos-pkg build "$T/src" --key "$T/k.pem" --out "$T" --name selftest --version 1.0 --summary 'recipe self-test' \
  --link /usr/local/bin/selftest=bin/selftest > /dev/null
privos-pkg --root "$T/root" --yes key add "$T/k.pem.pub" selftest > /dev/null
privos-pkg --root "$T/root" --yes install "$T/selftest-1.0-x86_64.pkg.tar" > /dev/null
privos-pkg --root "$T/root" verify > /dev/null
test -x "$T/root/opt/selftest/bin/selftest"
privos-pkg --root "$T/root" --yes remove selftest > /dev/null
test ! -e "$T/root/opt/selftest"
echo "pkg: ok (group pkgctl: $(getent group pkgctl | cut -d: -f4), privos-pkg $(privos-pkg version | cut -d' ' -f2), $(msgfmt --statistics -o /dev/null "$P/de.po" 2>&1 | tail -n1))"
