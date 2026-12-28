#!/bin/bash
# Cleaning up and Saving the Temporary System
# PKG: 
rm -rf /usr/share/{info,man,doc}/*

find /usr/{lib,libexec} -name \*.la -delete

rm -rf /tools

cd $LFS
tar -cJpf $HOME/lfs-temp-tools-13.1-systemd.tar.xz .
