#!/bin/bash
# PKG: strace-7.4
source /recipes/stage3/lib-B.sh
ac --enable-mpers=no --disable-gcc-Werror
strace -V | head -n 1
