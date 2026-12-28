#!/bin/bash
# PKG: cryptsetup-2.8.9
# Disk encryption: LUKS1/LUKS2 (installer option); also opens plain dm-crypt and VeraCrypt volumes. OpenSSL does the cryptography.
source /recipes/stage3/lib-B.sh
ac --with-crypto_backend=openssl --disable-ssh-token --disable-asciidoc --disable-nls --disable-python
cryptsetup --version
