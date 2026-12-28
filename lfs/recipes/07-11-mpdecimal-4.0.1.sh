#!/bin/bash
# mpdecimal-4.0.1
# PKG: mpdecimal-4.0.1
./configure --prefix=/usr    \
            --disable-static \
            --docdir=/usr/share/doc/mpdecimal-4.0.1

make

make install
