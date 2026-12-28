#!/bin/bash
# PKG: ell-0.83
# Embedded Linux Library: the base of iwd (D-Bus, netlink, crypto, TLS).
source /recipes/stage3/lib-B.sh
ac
pkg-config --modversion ell
