#!/bin/bash
# PKG: gpgme-2.3.1
# GnuPG Made Easy: libostree and Flatpak check the signatures of Flathub's commits with it (it talks to the gpg of the image).
# gpgme 2.x ships only the C library (and a Common Lisp binding that is not built here); no test suite is built.
source /recipes/stage3/lib-B.sh
ac --disable-languages --disable-gpg-test --disable-gpgsm-test --disable-g13-test --disable-gpgconf-test
pkg-config --modversion gpgme
