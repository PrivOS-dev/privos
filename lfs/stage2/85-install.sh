#!/bin/bash
# The installer: backend module, command, and the marker that makes the start menu offer it (runs in the chroot, idempotent).
# The screens are branding/ui/install_ui.py (installed by 82-start.sh).
set -euo pipefail
B=/recipes/branding
install -d -m755 /usr/lib/privos/install
install -m644 $B/install/privos_install.py $B/install/privos_install_text.py /usr/lib/privos/install/
python3 -m compileall -q /usr/lib/privos/install || true
cat > /usr/sbin/privos-install <<'EOT'
#!/bin/sh
exec python3 -I /usr/lib/privos/install/privos_install.py "$@"
EOT
chmod 755 /usr/sbin/privos-install
# this image is also the installation medium: the start menu shows "Install" while this file exists
install -d /etc/privos
: > /etc/privos/live
# on the text console (graphics not working, "text mode" entry) the login prompt says how to install; not copied to installed systems
install -d /etc/issue.d
printf '\033[1mInstall PrivOS:\033[0m log in as root, then type  privos-install text\n\n' > /etc/issue.d/50-privos-install.issue
echo "install: ok"
