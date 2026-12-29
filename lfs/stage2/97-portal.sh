#!/bin/bash
# The door between an app in a sandbox (Flatpak) and the desktop (runs in the chroot, idempotent): such an app asks for a file, wants to save one or has a
# link for the browser. xdg-desktop-portal (stage3 K-010) speaks with the apps; this script installs PrivOS's side of it (branding/portal):
#   /usr/lib/privos/privos-portal     the backend: passes every question on to the shell (Portal.qml makes the windows) and says that the desktop is dark
#   /usr/bin/fusermount3              no setuid program, and it mounts nothing itself: it asks the root side for the one place that is needed,
#   /usr/lib/privos/docs-mount        the root side: mounts /run/user/UID/doc, where an app finds the files that were chosen for it, and nothing else
# Sharing the screen (Discord and the like) is the work of xdg-desktop-portal-hyprland (stage3 L-020), only that part of it: the question and the red sign in the
# bar are the shell's (CastCard.qml, Casting.qml).
# Not in the Private session: there are no apps in a sandbox, and the guest is not in the group that may ask.
set -euo pipefail
B=/recipes/branding/portal
[ -x /usr/libexec/xdg-desktop-portal ] && [ -x /usr/libexec/xdg-document-portal ] || { echo "portal: run ./stage3.sh K first" >&2; exit 1; }
[ -x /usr/libexec/xdg-desktop-portal-hyprland ] || { echo "portal: run ./stage3.sh L first" >&2; exit 1; }
F="-std=gnu11 -O2 -Wall -Wextra -Werror -D_FORTIFY_SOURCE=3 -fstack-protector-strong -fcf-protection -fPIE -pie -Wl,-z,relro,-z,now,-z,noexecstack -s"
gcc $F -o /usr/lib/privos/privos-portal $B/privos-portal.c $(pkg-config --cflags --libs gio-unix-2.0 json-glib-1.0)
gcc $F -o /usr/bin/fusermount3 $B/fusermount3.c
install -m755 $B/docs-mount.py /usr/lib/privos/docs-mount
chmod 755 /usr/lib/privos/privos-portal /usr/bin/fusermount3
test -z "$(find /usr/bin/fusermount3 /usr/lib/privos/docs-mount /usr/lib/privos/privos-portal -perm /7022 -print)"        # no setuid, nobody else writes

install -d -m755 /usr/share/xdg-desktop-portal/portals
cat > /usr/share/xdg-desktop-portal/portals/privos.portal <<'EOT'
[portal]
DBusName=org.freedesktop.impl.portal.desktop.privos
Interfaces=org.freedesktop.impl.portal.FileChooser;org.freedesktop.impl.portal.AppChooser;org.freedesktop.impl.portal.Access;org.freedesktop.impl.portal.Settings;org.freedesktop.impl.portal.Notification;
UseIn=Hyprland
EOT
# (it could do more: screenshots, key presses and the control of mouse and keyboard are given to no app, so they are not named here)
cat > /usr/share/xdg-desktop-portal/portals/hyprland.portal <<'EOT'
[portal]
DBusName=org.freedesktop.impl.portal.desktop.hyprland
Interfaces=org.freedesktop.impl.portal.ScreenCast;
UseIn=Hyprland
EOT
# (this name goes before portals.conf when the desktop is Hyprland)
printf '[preferred]\ndefault=privos\norg.freedesktop.impl.portal.ScreenCast=hyprland\n' > /usr/share/xdg-desktop-portal/hyprland-portals.conf
cat > /usr/share/dbus-1/services/org.freedesktop.impl.portal.desktop.privos.service <<'EOT'
[D-BUS Service]
Name=org.freedesktop.impl.portal.desktop.privos
Exec=/usr/lib/privos/privos-portal
EOT
cat > /usr/share/dbus-1/services/org.freedesktop.impl.portal.desktop.hyprland.service <<'EOT'
[D-BUS Service]
Name=org.freedesktop.impl.portal.desktop.hyprland
Exec=/usr/libexec/xdg-desktop-portal-hyprland
EOT
chmod 644 /usr/share/xdg-desktop-portal/portals/{privos,hyprland}.portal /usr/share/xdg-desktop-portal/hyprland-portals.conf /usr/share/dbus-1/services/org.freedesktop.impl.portal.desktop.{privos,hyprland}.service

cat > /etc/systemd/system/privos-docs.socket <<'EOT'
[Unit]
Description=PrivOS: the place where an app finds the files that were chosen for it (group "gatewayctl", used by fusermount3)
[Socket]
ListenStream=/run/privos/docs.sock
SocketGroup=gatewayctl
SocketMode=0660
Accept=yes
MaxConnections=8
[Install]
WantedBy=sockets.target
EOT
# (nothing here may give the service a view of the files of its own, as ProtectSystem= and others do: what it mounts would be seen by nobody else)
cat > /etc/systemd/system/privos-docs@.service <<'EOT'
[Unit]
Description=PrivOS: mount the place for chosen files
CollectMode=inactive-or-failed
[Service]
ExecStart=/usr/lib/privos/docs-mount
StandardInput=socket
StandardOutput=journal
StandardError=journal
RuntimeMaxSec=20
UMask=0077
NoNewPrivileges=yes
CapabilityBoundingSet=CAP_SYS_ADMIN CAP_DAC_READ_SEARCH
DevicePolicy=closed
DeviceAllow=/dev/fuse rw
RestrictAddressFamilies=AF_UNIX
RestrictNamespaces=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
LockPersonality=yes
SystemCallArchitectures=native
SystemCallFilter=@system-service mount umount2
SystemCallFilter=~@privileged @resources
SystemCallFilter=mount umount2
SystemCallErrorNumber=EPERM
EOT
chmod 644 /etc/systemd/system/privos-docs.socket /etc/systemd/system/privos-docs@.service
systemctl enable privos-docs.socket
systemd-analyze verify /etc/systemd/system/privos-docs.socket 2>&1 | { grep -i "docs" || true; }
python3 -I -c "import ast; ast.parse(open('/usr/lib/privos/docs-mount').read())"
echo "portal: ok"
