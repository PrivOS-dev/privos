#!/bin/bash
# PKG: gnupg-2.5.25
source /recipes/stage3/lib-B.sh
ac --disable-nls --disable-doc --disable-ldap --disable-gnutls --disable-scdaemon --disable-tpm2d
gpg --version | head -n 3
