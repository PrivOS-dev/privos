#!/bin/bash
# PKG: glib-2.90.2
source /recipes/stage3/lib-B.sh
ms -Dtests=false -Dintrospection=disabled -Dman-pages=disabled -Ddocumentation=false \
   -Dsysprof=disabled -Dnls=disabled -Dselinux=disabled -Dlibelf=disabled -Dglib_debug=disabled
