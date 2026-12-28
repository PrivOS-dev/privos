#!/bin/bash
# PKG: hwdata-0.412
source /recipes/stage3/lib-B.sh
./configure --prefix=/usr --disable-blacklist
make install
