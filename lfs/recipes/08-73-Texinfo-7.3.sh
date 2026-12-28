#!/bin/bash
# Texinfo-7.3
# PKG: Texinfo-7.3
./configure --prefix=/usr

make

make install

make TEXMF=/usr/share/texmf install-tex

pushd /usr/share/info
  rm -fv dir
  for f in *
    do install-info $f dir 2>/dev/null || true
  done
popd
