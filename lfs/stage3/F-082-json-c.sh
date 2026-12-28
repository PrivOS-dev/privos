#!/bin/bash
# PKG: json-c-0.19
source /recipes/stage3/lib-B.sh
cm -DBUILD_STATIC_LIBS=OFF -DDISABLE_EXTRA_LIBS=ON -DBUILD_APPS=OFF
pkg-config --modversion json-c
