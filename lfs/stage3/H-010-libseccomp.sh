#!/bin/bash
# PKG: libseccomp-2.6.2
# Syscall filters (seccomp-bpf): bubblewrap and Flatpak build the filter of every app sandbox with it.
source /recipes/stage3/lib-B.sh
ac --disable-python
pkg-config --modversion libseccomp
