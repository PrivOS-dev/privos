#!/bin/bash
# PKG: harfbuzz-15.2.0
source /recipes/stage3/lib-B.sh
ms -Dfreetype=enabled -Dglib=disabled -Dgobject=disabled -Dcairo=disabled -Dicu=disabled \
   -Dgraphite2=disabled -Dchafa=disabled -Dtests=disabled -Dintrospection=disabled \
   -Ddocs=disabled -Dbenchmark=disabled -Dutilities=disabled
