#!/bin/bash
# PKG: wireplumber_0.5.21.orig
# The session manager of PipeWire: it looks at the sound cards (with the use-case profiles), links the programs to the speakers and
# microphones, remembers volumes and picks the default device. Uses the Lua of the system; no systemd or logind integration.
source /recipes/stage3/lib-B.sh
ms -Dintrospection=disabled -Ddoc=disabled -Dtests=false -Ddbus-tests=false -Dsystem-lua=true \
   -Dsystemd=disabled -Dsystemd-user-service=false -Dsystemd-system-service=false -Delogind=disabled
ls /usr/bin/wireplumber /usr/bin/wpctl
