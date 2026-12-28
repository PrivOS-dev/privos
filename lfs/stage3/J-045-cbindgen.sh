#!/bin/bash
# Build tool: C headers out of Rust code, for the NVIDIA driver. The only ready-made program in this group: Mozilla's own build (checksum in
# J-sources.sha256). It writes a header while Mesa is built and is not in the image.
source /recipes/stage3/lib-J.sh
install -Dm755 /sources/cbindgen-0.29.4-ubuntu22.04 $T/bin/cbindgen
cbindgen --version
