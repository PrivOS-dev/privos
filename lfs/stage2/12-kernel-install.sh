#!/bin/bash
# Installs the finished kernel from /sources/linux-7.1.8 (in case 10-kernel.sh stopped after the build).
# The build tree stays: the NVIDIA modules are built against it.
set -euo pipefail
cd /sources/linux-7.1.8
mkdir -p /boot
cp -fv arch/x86/boot/bzImage /boot/vmlinuz-privos
cp -fv System.map /boot/System.map-privos
cp -fv .config /boot/config-privos
