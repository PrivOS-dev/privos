#!/bin/bash
# PKG: rust-1.100.1-x86_64-unknown-linux-gnu
source /recipes/stage3/lib-B.sh
# vorgebautes Toolchain-Archiv von rust-lang.org (Pruefsumme in fetch-B.sh geprueft); nur zum Bauen noetig
./install.sh --prefix=/opt/rust --disable-ldconfig \
             --components=rustc,cargo,rust-std-x86_64-unknown-linux-gnu
for b in rustc cargo rustdoc; do ln -sfv /opt/rust/bin/$b /usr/bin/$b; done
rustc --version; cargo --version
