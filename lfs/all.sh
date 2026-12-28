#!/bin/bash
# Toolchain -> Chroot -> System (wiederaufnehmbar ueber rootfs/.state)
cd "$(dirname "$0")"
echo "start $(date +%T)" >> status.log
./build.sh toolchain >> toolchain.log 2>&1 || { echo "TOOLCHAIN FEHLER $(date +%T)" >> status.log; exit 1; }
if [ ! -e rootfs/.state/chroot-prep.done ]; then
  ./build.sh chroot-prep > chroot-prep.log 2>&1 || { echo "CHROOT-PREP FEHLER $(date +%T)" >> status.log; exit 1; }
  touch rootfs/.state/chroot-prep.done
fi
./build.sh system 07-07 08-99 >> system.log 2>&1 || { echo "SYSTEM FEHLER $(date +%T)" >> status.log; exit 1; }
echo "system ok $(date +%T)" >> status.log
