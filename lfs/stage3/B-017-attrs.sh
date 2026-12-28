#!/bin/bash
# PKG: attrs-26.1.0
source /recipes/stage3/lib-B.sh
# reines Python-Paket mit hatchling-Build; fuer libei genuegt der Quellcode im site-packages
d=$(python3 -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')
cp -rv src/attr src/attrs "$d"/
python3 -c 'import attr, attrs; print("attrs ok")'
