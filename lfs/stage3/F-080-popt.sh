#!/bin/bash
# PKG: popt-1.19
source /recipes/stage3/lib-B.sh
ac
pkg-config --modversion popt
