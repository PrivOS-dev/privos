#!/bin/bash
# PKG: librsvg-2.63.4
source /recipes/stage3/lib-B.sh
ms -Dintrospection=disabled -Dpixbuf=disabled -Dpixbuf-loader=disabled -Ddocs=disabled \
   -Dvala=disabled -Dtests=false
rm -rf "$CARGO_HOME"
