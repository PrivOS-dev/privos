#!/bin/bash
# PKG: curl-8.24.0
./configure --prefix=/usr --disable-static --with-openssl \
            --with-ca-bundle=/etc/ssl/certs/ca-bundle.crt \
            --without-libpsl --without-nghttp2 --without-brotli --without-libidn2 --disable-docs --disable-manual
make
make install
install -d /etc/ssl/certs
install -m644 /sources/cacert.pem /etc/ssl/certs/ca-bundle.crt
