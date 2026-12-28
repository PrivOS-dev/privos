#!/bin/bash
# Hardening without a rebuild (runs in the chroot, idempotent): setuid programs, umask, private home directories.
set -euo pipefail

# Only su (become root) and passwd (change your own password) keep the setuid bit; root can still use everything.
# unix_chkpwd (PAM, only for the Quickshell lock screen) is the one other setuid helper that may appear later.
for f in chage chfn chsh expiry gpasswd newgrp newgidmap newuidmap mount umount ping ping6 traceroute traceroute6; do
  p=/usr/bin/$f
  if [ -f "$p" ] && [ ! -L "$p" ]; then chmod u-s,g-s "$p"; fi
done
[ ! -f /usr/libexec/dbus-daemon-launch-helper ] || chmod u-s /usr/libexec/dbus-daemon-launch-helper
# Catch-all: whatever a package installs setuid/setgid later (e.g. ssh-keysign) loses it. Whitelist: su, passwd, unix_chkpwd.
while IFS= read -r f; do
  case "${f##*/}" in su|passwd|unix_chkpwd) ;; *) chmod u-s,g-s "$f" ;; esac
done < <(find /usr -xdev -type f \( -perm -4000 -o -perm -2000 \))

# Services PrivOS does not use. nsresourced/mountfsd hand UID ranges and mounts to user namespaces (containers); the sandboxes of
# Flatpak and the browser (Zen) make plain user namespaces themselves and do not need them, and nsresourced keeps five idle processes around; the rest are root-owned varlink/D-Bus endpoints nobody needs in this VM.
for u in systemd-nsresourced.socket systemd-nsresourced.service systemd-mountfsd.socket systemd-mountfsd.service \
         systemd-machined.socket systemd-machined.service systemd-portabled.service \
         systemd-sysext.socket systemd-sysext.service systemd-confext.service \
         systemd-factory-reset.socket systemd-repart.socket systemd-storage-block.socket systemd-storage-fs.socket \
         systemd-report-basic.socket systemd-report-cgroup.socket; do
  systemctl mask "$u" >/dev/null 2>&1 || true
done

# New files are private by default; home directories are only readable by their owner.
if grep -q '^UMASK' /etc/login.defs; then sed -i 's/^UMASK.*/UMASK\t\t077/' /etc/login.defs; else printf 'UMASK\t\t077\n' >> /etc/login.defs; fi
if grep -q '^HOME_MODE' /etc/login.defs; then sed -i 's/^HOME_MODE.*/HOME_MODE\t0700/' /etc/login.defs; else printf 'HOME_MODE\t0700\n' >> /etc/login.defs; fi
chmod 700 /root
[ ! -d /home/user ] || chmod 700 /home/user
echo "hardening: ok (setuid: $(find /usr -xdev -perm -4000 -type f | tr '\n' ' '))"
