#!/bin/bash
# PKG: tor-0.4.9.18
./configure --prefix=/usr --sysconfdir=/etc --localstatedir=/var \
            --disable-asciidoc --disable-unittests --disable-html-manual --disable-manpage
make
make install
getent group tor >/dev/null || groupadd -r -g 105 tor
getent passwd tor >/dev/null || useradd -r -u 105 -g tor -d /var/lib/tor -s /usr/sbin/nologin -c "Tor daemon" tor
install -d -m 700 -o tor -g tor /var/lib/tor
