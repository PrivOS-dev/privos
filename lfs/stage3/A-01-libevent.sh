#!/bin/bash
# PKG: libevent-2.1.13-stable
./configure --prefix=/usr --disable-static --disable-samples
make
make install
