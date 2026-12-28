#!/bin/bash
# PKG: glslang-16.7.0
# Build tool: the program glslangValidator (B-262 installs only the libraries, that is what Hyprland needs).
source /recipes/stage3/lib-J.sh
tool -DENABLE_OPT=OFF -DBUILD_EXTERNAL=OFF -DENABLE_GLSLANG_BINARIES=ON -DGLSLANG_TESTS=OFF -DBUILD_SHARED_LIBS=OFF
glslangValidator --version | head -n 3
