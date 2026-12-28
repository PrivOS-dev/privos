#!/bin/bash
# Runs INSIDE the chroot: a dry run of the kernel configuration, a few seconds instead of an hour. The fragments are merged over
# the .config of the last build into a scratch file, Kconfig resolves the dependencies, kcheck.py reports. Nothing is built and
# /sources/linux-7.1.8/.config stays as it is. Use it while editing kernel*.fragment; the result is /sources/kcfg-dryrun.config
# (tools/kernel-hw-audit.py --final reads it to list the options that Kconfig dropped); the full kcheck report is /sources/kcheck-dryrun.log.
#   ./stage2.sh run 11-kernel-config-check.sh
set -euo pipefail
cd /sources/linux-7.1.8
export KCONFIG_CONFIG=/sources/kcfg-dryrun.config
cp -f .config "$KCONFIG_CONFIG"
for f in kernel.fragment kernel-hw.fragment kernel-hw2.fragment; do
  [ -s "/recipes/stage2/$f" ] || continue
  scripts/kconfig/merge_config.sh -m "$KCONFIG_CONFIG" "/recipes/stage2/$f" > "/sources/merge-dryrun-$f.log" 2>&1 || true
done
make olddefconfig > /dev/null
python3 -I /recipes/stage2/kcheck.py "$KCONFIG_CONFIG" /recipes/stage2/kernel-required.txt \
  /recipes/stage2/kernel.fragment /recipes/stage2/kernel-hw.fragment /recipes/stage2/kernel-hw2.fragment > /sources/kcheck-dryrun.log || true
tail -3 /sources/kcheck-dryrun.log
echo "dry run done: $(grep -c '=[ym]$' "$KCONFIG_CONFIG") options on, $(grep -c '=m$' "$KCONFIG_CONFIG") of them modules"
