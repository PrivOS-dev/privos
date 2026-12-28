#!/bin/bash
# PKG: xdg-desktop-portal-1.22.2
# The door between an app in a sandbox (Flatpak) and the desktop: "choose a file", "open this link", and the folder through which such an app gets the one
# file that was chosen. The windows for it are ours (branding/portal, docs/FLATPAK.md).
# Without: GeoClue (location), gudev (USB devices), the units of systemd's user instance (PrivOS has none: D-Bus starts it), tests, documentation.
# GStreamer is not in PrivOS. It would only check the sounds that apps put into notifications: such a notification now comes without its sound.
source /recipes/stage3/lib-B.sh
python3 -I - <<'PY'
def edit(path, *pairs):
    s = open(path).read()
    for a, b in pairs:
        assert s.count(a) == 1, (path, a)
        s = s.replace(a, b)
    open(path, 'w').write(s)
edit('meson.build', ("gst_pbutils_dep = dependency('gstreamer-pbutils-1.0')\n", ''))
s = open('src/meson.build').read()
i, j = s.index('validate_sound_c_args = ['), s.index("configure_file(\n  input: 'xdg-desktop-portal-rewrite-launchers.service.in'")
open('src/meson.build', 'w').write(s[:i] + s[j:])
s = open('src/notification.c').read()
i = s.index('      if (!xdp_validate_sound (sealed_sound))')
j = s.index('      fd_sound = xdp_sealed_fd_to_handle (sealed_sound,', i)
open('src/notification.c', 'w').write(s[:i] + '      if (!xdp_validate_sound (sealed_sound))\n        return TRUE;   /* PrivOS: nothing here can check a sound: the notification comes without it */\n\n' + s[j:])
PY
ms -Dgeoclue=disabled -Dgudev=disabled -Dsystemd=disabled -Ddocumentation=disabled -Dman-pages=disabled -Dtests=disabled -Dinstalled-tests=false \
   -Dsandboxed-image-validation=enabled -Dsandboxed-sound-validation=disabled -Dflatpak-interfaces=enabled
# (units for a systemd that does not run here)
rm -rf /usr/lib/systemd/user/xdg-desktop-portal*.service /usr/lib/systemd/user/xdg-document-portal.service /usr/lib/systemd/user/xdg-permission-store.service
ls -la /usr/libexec/xdg-d* /usr/libexec/xdg-p* 2>/dev/null || ls -la /usr/lib/xdg-d* /usr/lib/xdg-p*
