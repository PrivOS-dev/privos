#!/bin/bash
# PKG: nano-9.4
source /recipes/stage3/lib-B.sh
ac --enable-utf8 --disable-nls
install -Dm644 doc/sample.nanorc /etc/nanorc
echo 'include "/usr/share/nano/*.nanorc"' >> /etc/nanorc
nano --version | head -n 1
