#!/bin/bash
# PKG: nftables-1.1.7
./configure --prefix=/usr --sysconfdir=/etc --disable-python --disable-man-doc \
            --with-cli=readline --without-json
make
make install
