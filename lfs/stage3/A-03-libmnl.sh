#!/bin/bash
# PKG: libmnl-1.0.5
./configure --prefix=/usr --disable-static
make
make install
