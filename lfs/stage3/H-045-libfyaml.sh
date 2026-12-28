#!/bin/bash
# PKG: libfyaml-0.9.6
# YAML parser (AppStream reads the DEP-11 catalogs of some repositories with it).
# --enable-portable-target: no per-CPU optimisations (the image has to run on every x86-64 computer).
source /recipes/stage3/lib-B.sh
ac --enable-portable-target --disable-network --disable-devmode
pkg-config --modversion libfyaml
