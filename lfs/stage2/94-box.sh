#!/bin/bash
# privos-box (runs in the chroot, idempotent): run a program so that it can reach only what its profile allows (Landlock).
#   /usr/bin/privos-box           the launcher, a small C program built here (it runs with your rights BEFORE the restriction exists:
#                                 no interpreter start-up, nothing in the environment can change what it does)
#   /usr/lib/privos/box/box.py    the part that never enforces anything: launcher entries (apps, set, wrap-desktop) and profile listing
#   /etc/privos/box/*.conf        the profiles; other recipes add drop-ins in /etc/privos/box/NAME.d/*.conf (for example the browser)
# Landlock is not a virtual machine and not a complete sandbox: docs/BOX.md says what it covers and what it does not.
set -euo pipefail
B=/recipes/branding/box

gcc -std=gnu11 -O2 -Wall -Wextra -D_FORTIFY_SOURCE=3 -fstack-protector-strong -fcf-protection -fPIE -pie \
    -Wl,-z,relro -Wl,-z,now -Wl,-z,noexecstack -o /usr/bin/privos-box $B/privos-box.c
chmod 755 /usr/bin/privos-box
install -Dm644 $B/box.py /usr/lib/privos/box/box.py
python3 -I -c "import ast, sys; ast.parse(open(sys.argv[1]).read())" /usr/lib/privos/box/box.py

install -d -m755 /etc/privos/box
install -m644 $B/profiles/*.conf /etc/privos/box/
# The kernel's TCP port rules miss TCP Fast Open (Landlock erratum 4): switch the client off (applied at boot by systemd-sysctl).
install -Dm644 $B/sysctl/90-privos-box.conf /etc/sysctl.d/90-privos-box.conf
# What the browsers need on top of the browser profile: inert until a program is started with that profile (see the file).
install -Dm644 $B/dropins/zen.conf /etc/privos/box/browser.d/20-zen.conf

# The program starts and every shipped profile is understood by the strict parser (--best-effort: this build host may have no Landlock).
privos-box --version >/dev/null
n=0
for f in /etc/privos/box/*.conf; do
  privos-box check --best-effort "$(basename "$f" .conf)" >/dev/null 2>/tmp/box-check.err || { cat /tmp/box-check.err >&2; exit 1; }
  n=$((n + 1))
done
rm -f /tmp/box-check.err
echo "box: ok ($n profiles, $(privos-box --version))"
