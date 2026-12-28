#!/bin/sh
# PrivOS zram swap: compressed swap in RAM. Capacity = half of the RAM (uncompressed), costs far less real memory.
set -eu
sys=/sys/block/zram0
case "${1:-start}" in
  start)
    if [ "$(cat $sys/disksize)" != 0 ]; then swapoff /dev/zram0 2>/dev/null || true; echo 1 > $sys/reset; fi
    mem_kb=$(awk '/^MemTotal:/ {print $2}' /proc/meminfo)
    echo zstd > $sys/comp_algorithm 2>/dev/null || true
    echo "$((mem_kb * 512))" > $sys/disksize
    mkswap -L privos-zram /dev/zram0 > /dev/null
    swapon --discard -p 100 /dev/zram0
    ;;
  stop)
    swapoff /dev/zram0 2>/dev/null || true
    echo 1 > $sys/reset
    ;;
esac
