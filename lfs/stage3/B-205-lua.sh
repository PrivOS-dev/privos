#!/bin/bash
# PKG: lua-5.5.1
source /recipes/stage3/lib-B.sh
make -C src -j"$J" linux MYCFLAGS="-fPIC"
make INSTALL_TOP=/usr install
cat > /usr/lib/pkgconfig/lua.pc <<'EOT'
prefix=/usr
libdir=${prefix}/lib
includedir=${prefix}/include

Name: Lua
Description: An Extensible Extension Language
Version: 5.5.1
Libs: -L${libdir} -llua -lm -ldl
Cflags: -I${includedir}
EOT
pkg-config --modversion lua
