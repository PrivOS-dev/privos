#!/bin/bash
# Wartet auf den laufenden Stufe-B-Build (PID als Argument) und startet danach, nur wenn B komplett ist, Stufe C.
#   ./tools/chain-C.sh <PID von stage3.sh B>
cd "$(dirname "$0")/.."
while kill -0 "$1" 2>/dev/null; do sleep 15; done
if [ -e rootfs/.state/B-292-foot.sh.done ]; then
  echo "== Stufe B komplett ($(date +%T)), starte Stufe C ==" >> stage3C.log
  exec ./stage3.sh C >> stage3C.log 2>&1
else
  echo "== Stufe B unvollstaendig ($(date +%T)): Stufe C nicht gestartet ==" >> stage3C.log
fi
