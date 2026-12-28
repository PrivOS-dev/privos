#!/bin/bash
# PKG: pulseaudio-17.0
source /recipes/stage3/lib-B.sh
# Only the client libraries (libpulse, libpulse-simple) and the small command line tools (pactl, pacat, ...): -Ddaemon=false builds no
# sound server (no modules, no libltdl, no tdb database). Every optional feature is off: the library then needs libc, libm and its own
# libpulsecommon, nothing else.
ms -Ddaemon=false -Dclient=true -Ddoxygen=false -Dman=false -Dtests=false \
   -Dasyncns=disabled -Davahi=disabled -Dbluez5=disabled -Dbluez5-gstreamer=disabled -Dconsolekit=disabled -Ddbus=disabled \
   -Delogind=disabled -Dfftw=disabled -Dglib=disabled -Dgsettings=disabled -Dgstreamer=disabled -Dgtk=disabled -Djack=disabled \
   -Dlirc=disabled -Dopenssl=disabled -Dorc=disabled -Doss-output=disabled -Dsoxr=disabled -Dspeex=disabled -Dsystemd=disabled \
   -Dtcpwrap=disabled -Dudev=disabled -Dvalgrind=disabled -Dx11=disabled -Dwebrtc-aec=disabled
# a client that cannot reach a server must not try to start one (there is no pulseaudio program here; PipeWire is the server)
if [ -e /etc/pulse/client.conf ]; then
  grep -q '^autospawn' /etc/pulse/client.conf && sed -i 's/^;\? *autospawn *=.*/autospawn = no/' /etc/pulse/client.conf || echo 'autospawn = no' >> /etc/pulse/client.conf
fi
ldconfig
pkg-config --modversion libpulse
ls -la /usr/lib/libpulse.so.0
echo "--- libraries that libpulse cannot find (must be empty):"; ldd /usr/lib/libpulse.so.0 | grep "not found" || echo none
