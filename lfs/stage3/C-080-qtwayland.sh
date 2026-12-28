#!/bin/bash
# PKG: qtwayland-everywhere-src-6.12.1
source /recipes/stage3/lib-B.sh
J=6; cm -DQT_BUILD_EXAMPLES=OFF -DQT_BUILD_TESTS=OFF -DFEATURE_wayland_server=OFF
