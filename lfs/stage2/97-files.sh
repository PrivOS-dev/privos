#!/bin/bash
# PrivOS Files (runs in the chroot, idempotent): the file manager with the encrypted vault.
# Its window is QML and part of the Plume shell (branding/shell/Files*.qml); this script installs what runs behind it:
#   /usr/lib/privos/files/privos_files/   the helper process of the window (`privos-files backend`: lists, copies, shows previews and is
#                                         the only process that ever holds the key of the vault)
#   /usr/lib/privos/files/pvault/         the vault library: PrivOS's own format (vault/FORMAT.md), no network code
#   /usr/bin/privos-files                 backend | selftest | [PATH] (opens the window)
#   /usr/bin/pvault                       the command line of the vault (make, check, back up, rescue)
#   /usr/bin/privos-type, privos-qr       types a login into the window in front; reads the QR codes in a picture of the screen (both get and give
#                                         everything through pipes, and the helper starts them)
#   /usr/share/applications/privos-files.desktop, the icon   the launcher entry (`privos-shell files`, Super+E) and the handler of folders
#   /usr/share/applications/privos-vault.desktop, the icon   the entry for passwords, 2FA codes and notes (`privos-shell vault logins`)
# Nothing here is privileged: no setuid file, no system service, no mount (docs/FILES.md says what that means for USB sticks).
set -euo pipefail
B=/recipes/branding/files
command -v python3 >/dev/null || { echo "files: python3 is missing" >&2; exit 1; }
test -d $B/privos_files && test -d $B/pvault || { echo "files: $B is incomplete" >&2; exit 1; }

rm -rf /usr/lib/privos/files
install -d -m755 /usr/lib/privos/files/privos_files /usr/lib/privos/files/pvault
install -m644 $B/privos_files/*.py /usr/lib/privos/files/privos_files/
install -m644 $B/pvault/*.py       /usr/lib/privos/files/pvault/
install -Dm755 $B/bin/privos-files /usr/bin/privos-files
install -Dm755 $B/bin/pvault       /usr/bin/pvault
install -Dm644 $B/privos-files.desktop /usr/share/applications/privos-files.desktop
install -Dm644 $B/privos-files.svg     /usr/share/icons/hicolor/scalable/apps/privos-files.svg
install -Dm644 $B/privos-vault.desktop /usr/share/applications/privos-vault.desktop
install -Dm644 $B/privos-vault.svg     /usr/share/icons/hicolor/scalable/apps/privos-vault.svg

[ -e /usr/lib/libquirc.a ] || { echo "files: run ./stage3.sh K first (quirc)" >&2; exit 1; }
P=$(mktemp -d); S=/recipes/branding/src; X=$S/virtual-keyboard-unstable-v1.xml; N=$P/virtual-keyboard-unstable-v1
C='gcc -std=gnu11 -O2 -Wall -Wextra -Werror -D_FORTIFY_SOURCE=3 -fstack-protector-strong -fcf-protection -fPIE -pie -Wl,-z,relro,-z,now -s'
wayland-scanner client-header $X $N-client-protocol.h
wayland-scanner private-code $X $N.c
$C -I$P -o /usr/bin/privos-type $S/privos-type.c $N.c -lwayland-client
$C -o /usr/bin/privos-qr $S/privos-qr.c -lquirc -lm
rm -r "$P"
printf 'aB\t#\n' | privos-type --keymap | grep -q 'xkb_keymap'
printf 'P6\n40 40\n255\n%04800d' 0 | privos-qr
# "Open": which program opens what. GLib (`gio open`) reads mimeinfo.cache, made from the MimeType lines of all programs by our own small
# update-desktop-database (Flatpak runs it under this name for its apps), and mimeapps.list, which says what the system's programs open.
# xdg-open and xdg-terminal-exec are the names under which programs look for "open this" and "run this in a terminal"
install -Dm755 $B/bin/update-desktop-database /usr/bin/update-desktop-database
install -Dm755 $B/bin/xdg-terminal-exec       /usr/bin/xdg-terminal-exec
install -Dm755 $B/bin/xdg-open                /usr/bin/xdg-open
install -Dm644 $B/mimeapps.list               /usr/share/applications/mimeapps.list
update-desktop-database /usr/share/applications
while read -r kind app; do
  # (the first line of the answer; no `| grep -q`: with pipefail that fails when gio is still writing)
  said=$(LC_ALL=C gio mime "$kind"); said=${said%%$'\n'*}
  case "$said" in "Default application for "*": $app.desktop") ;; *) echo "files: $kind does not open with $app ($said)" >&2; exit 1 ;; esac
done <<'EOT'
inode/directory privos-files
text/plain vim
text/x-python3 vim
application/json vim
application/x-shellscript vim
text/html zen-open
application/pdf zen-open
image/png zen-open
image/svg+xml zen-open
audio/mpeg zen-open
video/webm zen-open
x-scheme-handler/https zen-open
EOT

for f in /usr/lib/privos/files/privos_files/*.py /usr/lib/privos/files/pvault/*.py /usr/bin/privos-files /usr/bin/pvault; do
  python3 -I -c "import ast, sys; ast.parse(open(sys.argv[1]).read())" "$f"
done
# nothing may be setuid or world-writable, and no byte code is shipped
test -z "$(find /usr/lib/privos/files /usr/bin/privos-files /usr/bin/pvault \( -perm -4000 -o -perm -2000 -o -perm -002 \) -print)"
test -z "$(find /usr/lib/privos/files -name '__pycache__' -print)"

# the helper starts, makes a throw-away vault with the lightest settings in a temporary folder, writes, reads, and refuses a wrong password
privos-files selftest
