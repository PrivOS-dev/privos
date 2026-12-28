#!/bin/bash
# PKG: libepoxy-1.5.10
source /recipes/stage3/lib-B.sh
# OpenGL function loader of GTK 3. GLX is switched on only because GTK 3's X11 back end includes <epoxy/glx.h>: epoxy loads
# libGL lazily when something asks for GLX, and nothing does here (Mesa has no GLX and no libGL; the Wayland back end uses EGL)
ms -Dtests=false -Ddocs=false -Dglx=yes -Degl=yes -Dx11=true
pkg-config --modversion epoxy
