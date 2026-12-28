#!/bin/bash
# PKG: xdg-dbus-proxy-0.1.9
# Filters the D-Bus traffic of a sandboxed app (it may only talk to the names its permissions allow).
source /recipes/stage3/lib-B.sh
ms -Dman=disabled -Dtests=false -Dinstalled_tests=false
test -x /usr/bin/xdg-dbus-proxy
xdg-dbus-proxy --version
