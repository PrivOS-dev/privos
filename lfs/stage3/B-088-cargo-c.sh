#!/bin/bash
source /recipes/stage3/lib-B.sh
# cargo-c (vorgebaut, Pruefsumme in fetch-B.sh gegen GitHub geprueft): librsvg baut damit seine C-Bibliothek
install -d /tmp/cargoc
tar -xf /sources/cargo-c-0.10.28-x86_64-unknown-linux-musl.tar.gz -C /tmp/cargoc
install -m755 /tmp/cargoc/cargo-capi /tmp/cargoc/cargo-cbuild /tmp/cargoc/cargo-cinstall /tmp/cargoc/cargo-ctest /usr/bin/
rm -rf /tmp/cargoc
cargo cbuild --version
