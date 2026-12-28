#!/bin/bash
# PKG: cairo-1.18.6
source /recipes/stage3/lib-B.sh
# cairo again, now with the Xlib surface: GTK 3's X11 back end draws through it, and the browser's libxul needs that back end's
# symbols (it is linked with -z now) even when it runs on Wayland. Same options as stage3/B-060-cairo.sh except xlib=enabled;
# same version and ABI, the library only gets more symbols (and needs libX11/libXrender/libXext, which the image has now).
ms -Dtests=disabled -Dxlib=enabled -Dxcb=disabled -Dxlib-xcb=disabled -Dquartz=disabled \
   -Dgtk2-utils=disabled -Dspectre=disabled -Dsymbol-lookup=disabled -Dtee=disabled \
   -Dzlib=enabled -Dpng=enabled -Dfontconfig=enabled -Dfreetype=enabled -Dglib=enabled
pkg-config --modversion cairo-xlib
