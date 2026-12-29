#!/bin/bash
# PKG: xdg-desktop-portal-hyprland-1.5.0
# Sharing the screen: the part that hands the pictures of a screen or of a window to an app (over PipeWire), when xdg-desktop-portal asks for it.
# Our patch (xdg-desktop-portal-hyprland-1.5.0-privos.patch):
#   - the question what may be seen is asked by the shell (CastCard.qml), not by a window of its own (which would need another toolkit), and it does not hold up
#     what is shared already;
#   - it is asked every time: nothing is remembered, and nothing an app brings along counts;
#   - as long as it films there is a connection to the shell: the sign in the bar. No sign, no pictures. A click on it ends the sharing, and the app is told;
#   - no pictures while the screen is locked;
#   - no settings from the home folder (only /etc/privos/xdph.conf, which PrivOS does not have).
# Of its four interfaces PrivOS uses one, ScreenCast (stage2/97-portal.sh): screenshots, key presses and the control of mouse and keyboard are not given to apps.
source /recipes/stage3/lib-B.sh
patch -Np1 -i /recipes/stage3/xdg-desktop-portal-hyprland-1.5.0-privos.patch
cm -DSYSTEMD_SERVICES=OFF -DCMAKE_INSTALL_LIBEXECDIR=libexec
# (its own files would offer more than that: 97-portal.sh writes the ones that count)
rm -f /usr/share/xdg-desktop-portal/portals/hyprland.portal /usr/share/dbus-1/services/org.freedesktop.impl.portal.desktop.hyprland.service
rm -rf /usr/lib/systemd/user/xdg-desktop-portal-hyprland.service
ls -la /usr/libexec/xdg-desktop-portal-hyprland
