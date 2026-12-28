#!/bin/bash
# PKG: iniparser-4.3.2
source /recipes/stage3/lib-B.sh
cm -DBUILD_SHARED_LIBS=ON -DBUILD_DOCS=OFF -DBUILD_EXAMPLES=OFF
