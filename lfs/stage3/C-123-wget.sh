#!/bin/bash
# PKG: wget-1.25.0
source /recipes/stage3/lib-B.sh
# OpenSSL 4 has no SSLv3_client_method(); wget 1.25 guards that case with OPENSSL_NO_SSL3_METHOD
CPPFLAGS=-DOPENSSL_NO_SSL3_METHOD ac --with-ssl=openssl --disable-nls --disable-iri --disable-pcre --disable-pcre2 --without-libpsl --without-libidn \
   --without-libidn2 --without-metalink --without-libuuid --without-gpgme --disable-ntlm
wget --version | head -n 1
