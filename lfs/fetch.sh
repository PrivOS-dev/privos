#!/bin/bash
# Laedt Quellen laut LFS-13.1-systemd wget-list (parallel, 6 gleichzeitig) und prueft md5.
set -uo pipefail
cd "$(dirname "$0")"; source config.env
mkdir -p "$LFS/sources"; cd "$LFS/sources"
cat ../../book/wget-list | xargs -P6 -I{} sh -c 'f=$(basename {}); [ -s "$f" ] || curl -fsSL --retry 3 -o "$f.part" {} && mv "$f.part" "$f" || echo "FEHLER {}" >> fetch-errors.log'
cp ../../book/md5sums . ; md5sum -c md5sums 2>&1 | grep -v ': OK$' || echo "alle md5 ok"
