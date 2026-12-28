#!/bin/bash
# PKG: pugixml-1.16
source /recipes/stage3/lib-B.sh
cm -DBUILD_SHARED_LIBS=ON -DPUGIXML_BUILD_TESTS=OFF
