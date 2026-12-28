#!/bin/bash
# PKG: pango-1.58.3
source /recipes/stage3/lib-B.sh
ms -Dintrospection=disabled -Dbuild-testsuite=false -Dbuild-examples=false -Ddocumentation=false \
   -Dlibthai=disabled -Dxft=disabled -Dsysprof=disabled -Dfontconfig=enabled -Dcairo=enabled
