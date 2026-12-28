#!/bin/bash
# Kmod-34.2
# PKG: Kmod-34.2
mkdir -p build
cd       build

meson setup --prefix=/usr ..    \
            --buildtype=release \
            -D manpages=false

ninja

ninja install
