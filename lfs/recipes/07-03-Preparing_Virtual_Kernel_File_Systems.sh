#!/bin/bash
# Preparing Virtual Kernel File Systems
# PKG: 
mkdir -pv $LFS/{dev,proc,sys,run}

if [ -h $LFS/dev/shm ]; then
  install -v -d -m 1777 $LFS$(realpath /dev/shm)
else
  mount -vt tmpfs -o nosuid,nodev tmpfs $LFS/dev/shm
fi
