#!/bin/bash
# PKG: gtk-3.24.52
source /recipes/stage3/lib-B.sh
# X11 and Wayland back ends (the browser picks Wayland itself when WAYLAND_DISPLAY is set); file printing only (no CUPS),
# no demos/tests/docs/introspection, no cloud providers/tracker
ms -Dx11_backend=true -Dwayland_backend=true -Dbroadway_backend=false -Dxinerama=yes \
   -Dprint_backends=file -Dcolord=no -Dcloudproviders=false -Dtracker3=false -Dprofiler=false \
   -Dintrospection=false -Dgtk_doc=false -Dman=false -Ddemos=false -Dexamples=false -Dtests=false \
   -Dinstalled_tests=false -Dbuiltin_immodules=backend
glib-compile-schemas /usr/share/glib-2.0/schemas
gtk-query-immodules-3.0 --update-cache || true
ldconfig
pkg-config --modversion gtk+-3.0
echo "--- libraries that libgtk-3 cannot find (must be empty):"; ldd /usr/lib/libgtk-3.so.0 | grep "not found" || echo none
