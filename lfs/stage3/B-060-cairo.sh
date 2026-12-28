#!/bin/bash
# PKG: cairo-1.18.6
source /recipes/stage3/lib-B.sh
ms -Dtests=disabled -Dxlib=disabled -Dxcb=disabled -Dxlib-xcb=disabled -Dquartz=disabled \
   -Dgtk2-utils=disabled -Dspectre=disabled -Dsymbol-lookup=disabled -Dtee=disabled \
   -Dzlib=enabled -Dpng=enabled -Dfontconfig=enabled -Dfreetype=enabled -Dglib=enabled
