#!/bin/bash
# PKG: bubblewrap-0.13.1
# The sandbox launcher of Flatpak. Since 0.12 it has NO setuid mode: it needs unprivileged user namespaces (CONFIG_USER_NS=y), and the
# binary is installed plain (mode 755, not setuid).
source /recipes/stage3/lib-B.sh
ms -Dman=disabled -Dbash_completion=disabled -Dzsh_completion=disabled -Dselinux=disabled -Dtests=false
test -x /usr/bin/bwrap
test ! -u /usr/bin/bwrap
bwrap --version
