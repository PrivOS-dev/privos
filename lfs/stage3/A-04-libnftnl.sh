#!/bin/bash
# PKG: libnftnl-1.3.2
./configure --prefix=/usr --disable-static
make
make install
