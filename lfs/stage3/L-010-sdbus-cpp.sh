#!/bin/bash
# PKG: sdbus-cpp-2.4.0
# D-Bus for C++ (on top of libsystemd). Only the next recipe needs it.
source /recipes/stage3/lib-B.sh
cm -DBUILD_SHARED_LIBS=ON -DSDBUSCPP_BUILD_CODEGEN=OFF -DSDBUSCPP_BUILD_DOCS=OFF -DSDBUSCPP_BUILD_TESTS=OFF -DSDBUSCPP_BUILD_EXAMPLES=OFF
