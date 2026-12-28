#!/bin/bash
# PKG: libjpeg-turbo-3.2.1
source /recipes/stage3/lib-B.sh
cm -DENABLE_STATIC=FALSE -DWITH_JPEG8=1 -DWITH_JAVA=0 -DCMAKE_INSTALL_DOCDIR=/usr/share/doc/libjpeg-turbo
