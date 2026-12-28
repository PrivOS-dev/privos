#!/bin/bash
# Findutils-4.11.0
# PKG: Findutils-4.11.0
./configure --prefix=/usr --localstatedir=/var/lib/locate

make

make install
