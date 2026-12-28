#!/bin/bash
# PKG: at-spi2-core-2.62.2
source /recipes/stage3/lib-B.sh
# libatk-1.0 and libatk-bridge-2.0 (GTK 3 links against both) and the accessibility bus. No X11 part, no systemd user units,
# the bus is the plain dbus-daemon. The session starts no accessibility bus launcher; the browser wrapper sets GTK_A11Y=none.
ms -Dx11=disabled -Dintrospection=disabled -Ddocs=false -Dgtk2_atk_adaptor=false \
   -Ddefault_bus=dbus-daemon -Ddbus_daemon=/usr/bin/dbus-daemon -Duse_systemd=false
pkg-config --modversion atk atk-bridge-2.0 atspi-2
