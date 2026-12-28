#!/bin/bash
# PKG: xxhash-0.8.4
source /recipes/stage3/lib-B.sh
make -j$J PREFIX=/usr LIBDIR=/usr/lib
make PREFIX=/usr LIBDIR=/usr/lib install
rm -f /usr/lib/libxxhash.a
pkg-config --modversion libxxhash
